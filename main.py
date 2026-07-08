"""
AI狼人杀游戏入口
"""

import argparse
import random
import re
from game import Game
from host import GameHost
from config import LLM_CONFIG, GAME_RULES, ROLE_CONFIGS
from llm import get_llm_client


def _parse_target_id(text: str, valid_ids):
    """从AI回复中解析出一个有效的玩家编号，解析不到返回None"""
    if not text or str(text).startswith("[API错误"):
        return None
    # 优先匹配"玩家X号""X号""击杀X""查验X"等
    for pat in [r'玩家\s*(\d+)', r'(\d+)\s*号', r'击杀\s*(\d+)', r'查验\s*(\d+)',
                r'投\s*(\d+)', r'目标[^\d]*(\d+)']:
        m = re.search(pat, str(text))
        if m and int(m.group(1)) in valid_ids:
            return int(m.group(1))
    # 兜底：第一个落在合法范围内的数字
    for n in re.findall(r'\d+', str(text)):
        if int(n) in valid_ids:
            return int(n)
    return None


def _decide_werewolf_kill(game, host, args, human):
    """多狼协商决定击杀目标。人类狼人的选择优先，AI狼按多数票。
    支持自刀（目标含狼队友/自己）与主动空刀。"""
    werewolves = [p for p in game.get_alive_players() if p.role_name == "狼人"]
    # 允许自刀：可下刀目标为所有存活玩家（含狼队友与自己）
    targets = [p.player_id for p in game.get_alive_players()]
    if not targets:
        return
    
    # 人类是狼人：人类选择为最终决定
    if human and human.is_alive and human.role_name == "狼人":
        teammates = [p.player_id for p in werewolves if p.player_id != human.player_id]
        if teammates:
            print(f"   （你的狼人队友：{teammates}）")
        print(f"   （可击杀的目标：{targets}，可自刀；直接回车=空刀）")
        user_input = input("   你们要击杀谁？（输入玩家编号，空刀请直接回车）: ")
        raw = user_input.strip()
        if not raw:
            print("   狼队选择空刀，今晚不杀人")
            return
        try:
            tid = int(raw)
            if tid in targets:
                game.process_night_action(human.player_id, str(tid))
                return
        except ValueError:
            pass
        print("   无效输入，本回合狼队空刀")
        return
    
    # 全AI狼队：先轮流"狼聊"提名（每只狼能看到前面队友的提名），再按票数决定
    if not werewolves:
        return
    if args.dry_run:
        game.game_state["werewolf_target"] = random.choice(targets)
        return
    teammate_map = {w.player_id: [p.player_id for p in werewolves if p.player_id != w.player_id]
                    for w in werewolves}
    discussion = []  # 累积的狼队讨论记录，供后发言的狼参考
    votes = {}
    skip_votes = 0
    proposals = []  # [(wolf_id, target_or_None)]
    for wolf in werewolves:
        mates = teammate_map[wolf.player_id]
        mates_text = ("、".join(f"玩家{m}号" for m in mates)) if mates else "无（你是独狼）"
        if discussion:
            discuss_text = "你的狼队友目前的提名：\n" + "\n".join(discussion)
        else:
            discuss_text = "你是今晚第一个发言的狼人，请先给出提名。"
        prompt = (f"现在是狼人夜晚密谈。你的狼队友是：{mates_text}。"
                  f"今晚可对以下任一存活玩家下刀：{targets}（可自刀骗药，也可空刀）。\n"
                  f"{discuss_text}\n"
                  f"请结合队友意见给出你的提名，回复'击杀玩家X号'（X为编号）或'空刀'，可附一句简短理由。")
        action = host.get_player_action(wolf.player_id, wolf.role_name, game.game_state, prompt)
        if action and ("空刀" in str(action) or "跳过" in str(action)):
            skip_votes += 1
            proposals.append((wolf.player_id, None))
            discussion.append(f"玩家{wolf.player_id}号：提议空刀")
            continue
        tid = _parse_target_id(action, targets)
        proposals.append((wolf.player_id, tid))
        if tid:
            votes[tid] = votes.get(tid, 0) + 1
            discussion.append(f"玩家{wolf.player_id}号：提议击杀玩家{tid}号")
        else:
            discussion.append(f"玩家{wolf.player_id}号：（未给出明确目标）")
    if votes:
        max_v = max(votes.values())
        # 空刀票多于最高击杀票则空刀
        if skip_votes > max_v:
            return
        chosen = random.choice([t for t, v in votes.items() if v == max_v])
        game.game_state["werewolf_target"] = chosen
    elif skip_votes > 0:
        # 所有狼都选择空刀
        return
    else:
        # 解析失败兜底，随机选一个目标
        game.game_state["werewolf_target"] = random.choice(targets)


def _trigger_hunter_shot(game, host, args, hunter):
    """猎人开枪逻辑（猎人此时已死亡）。返回被带走的玩家编号列表（含连锁）。"""
    extra_deaths = []
    if getattr(hunter, "has_shot", False):
        return extra_deaths
    hunter.has_shot = True
    valid = [p.player_id for p in game.get_alive_players()]
    if not valid:
        return extra_deaths
    print(f"🔫 玩家{hunter.player_id}号是猎人，可以开枪带走一名玩家！")
    if hunter.is_human:
        user_input = input(f"   你要开枪带走谁？（{valid}，回车放弃）: ")
        try:
            shot = int(user_input.strip())
            if shot not in valid:
                shot = None
        except ValueError:
            shot = None
    elif args.dry_run:
        shot = random.choice(valid)
    else:
        action = host.get_player_action(hunter.player_id, hunter.role_name, game.game_state,
                                        f"你是猎人，临死前可以开枪带走一名玩家：{valid}。回复'开枪玩家X号'。")
        shot = _parse_target_id(action, valid)
    
    if shot:
        shot_player = next((p for p in game.players if p.player_id == shot), None)
        if shot_player and shot_player.is_alive:
            shot_player.die()
            print(f"🔫 玩家{hunter.player_id}号开枪带走了玩家{shot}号！")
            game.game_state["public_history"].append(
                f"猎人玩家{hunter.player_id}号开枪带走了玩家{shot}号。")
            extra_deaths.append(shot)
            # 被枪杀的玩家即使是猎人也不能再开枪（标准规则：被枪带走不触发开枪）
            # 但若被带走的是警长，需移交/撕毁警徽
            _handle_sheriff_death(game, host, args, shot_player)
    return extra_deaths


def _handle_sheriff_death(game, host, args, dead_player):
    """警长出局后移交或撕毁警徽。仅当 dead_player 当前是警长时生效。"""
    if game.game_state.get("sheriff") != dead_player.player_id:
        return
    pid = dead_player.player_id
    alive = [p.player_id for p in game.get_alive_players()]
    if not alive:
        game.game_state["sheriff"] = None
        return
    if dead_player.is_human:
        ans = input(f"   你（玩家{pid}号）是警长，移交警徽给谁？（{alive}，回车=撕掉警徽）: ").strip()
        try:
            nid = int(ans)
            new_id = nid if nid in alive else None
        except ValueError:
            new_id = None
    elif args.dry_run:
        new_id = random.choice(alive + [None])
    else:
        action = host.get_player_action(
            pid, dead_player.role_name, game.game_state,
            f"你是警长，现在你出局了。你可以把警徽移交给一名存活玩家{alive}，也可以撕掉警徽不移交。"
            f"回复'移交玩家X号'或'撕掉警徽'。")
        if action and "撕" in str(action):
            new_id = None
        else:
            new_id = _parse_target_id(action, alive)
    if new_id:
        game.game_state["sheriff"] = new_id
        print(f"🎖️ 警徽移交给玩家{new_id}号。")
        game.game_state["public_history"].append(
            f"警长玩家{pid}号将警徽移交给玩家{new_id}号。")
    else:
        game.game_state["sheriff"] = None
        print(f"🎖️ 玩家{pid}号撕掉了警徽，本局不再有警长。")
        game.game_state["public_history"].append(f"警长玩家{pid}号撕掉了警徽。")


def _tally_votes(results, sheriff_id):
    """统计票数，警长的票记 1.5 票。返回 {votee_id: 票数}。"""
    counts = {}
    for voter_id, votee in results.items():
        weight = 1.5 if (sheriff_id is not None and voter_id == sheriff_id) else 1.0
        counts[votee] = counts.get(votee, 0) + weight
    return counts


def _format_vote_groups(results):
    """把 {voter: votee} 按被投对象分组，投同一人的票主归到一起。
    返回展示用文本行列表，按得票人数从多到少、编号从小到大排序。"""
    groups = {}
    for voter_id, votee in results.items():
        groups.setdefault(votee, []).append(voter_id)
    lines = []
    for votee, voters in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        voters_text = "、".join(f"玩家{v}号" for v in sorted(voters))
        lines.append(f"玩家{votee}号 ← {voters_text}（{len(voters)}票）")
    return lines


def _print_vote_results(game, results, title):
    """打印投票结果：按被投对象分组展示，并记录到投票流水供赛后复盘使用。"""
    game.game_state.setdefault("vote_log", []).append(
        {"title": title.rstrip("：:"), "results": dict(results)})
    print(f"\n{title}")
    lines = _format_vote_groups(results)
    if lines:
        for ln in lines:
            print(ln)
    else:
        print("（无人投票）")


def _run_sheriff_election(game, host, args):
    """首日警长竞选：上警 -> 竞选发言 -> 警下玩家投票 -> 当选/流警。
    结果写入 game.game_state['sheriff']。"""
    alive = game.get_alive_players()
    print("\n=== 🎖️ 警长竞选 ===")
    # 1. 决定上警名单
    candidates = []
    for p in alive:
        if p.is_human:
            ans = input(f"你（玩家{p.player_id}号）是否上警竞选警长？(y/n): ").strip().lower()
            if ans == "y":
                candidates.append(p)
        elif args.dry_run:
            if random.random() < 0.5:
                candidates.append(p)
        else:
            action = host.get_player_action(
                p.player_id, p.role_name, game.game_state,
                "现在是首日警长竞选。警长投票权为1.5票、可决定白天发言方向，但也更容易成为狼人目标。"
                "你是否上警竞选？回复'上警'或'不上警'，可附简短理由。")
            if action and "上警" in str(action) and "不上警" not in str(action):
                candidates.append(p)

    if not candidates:
        print("无人上警，本局无警长。")
        game.game_state["sheriff"] = None
        game.game_state["public_history"].append("【警长竞选】无人上警，本局无警长。")
        return
    if len(candidates) == len(alive):
        print("全员上警，警徽流失，本局无警长。")
        game.game_state["sheriff"] = None
        game.game_state["public_history"].append("【警长竞选】全员上警，警徽流失。")
        return

    cand_ids = [p.player_id for p in candidates]
    print(f"上警玩家：{cand_ids}")
    game.game_state["public_history"].append(f"【警长竞选】上警玩家：{cand_ids}")

    # 2. 竞选发言
    for p in candidates:
        if p.is_human:
            sp = input(f"你（玩家{p.player_id}号）的竞选发言：").strip() or "（沉默）"
        elif args.dry_run:
            sp = f"（测试模式）玩家{p.player_id}号的竞选发言。"
        else:
            sp = host.get_player_action(
                p.player_id, p.role_name, game.game_state,
                f"你（玩家{p.player_id}号）正在竞选警长，请做竞选发言争取选票（50字以内）。")
        print(f"玩家{p.player_id}号（竞选）：{sp}")
        game.game_state["public_history"].append(f"【警长竞选】玩家{p.player_id}号说：{sp}")

    # 3. 警下玩家（未上警者）投票
    voters = [p for p in alive if p.player_id not in cand_ids]
    if not voters:
        print("无警下玩家投票，警徽流失。")
        game.game_state["sheriff"] = None
        game.game_state["public_history"].append("【警长竞选】无警下玩家投票，警徽流失。")
        return

    results = _collect_votes(game, host, args, voters, cand_ids)
    _print_vote_results(game, results, "警长投票结果：")
    count = _tally_votes(results, None)  # 竞选阶段尚无警长，均为1票
    if not count:
        print("无人投票，警徽流失。")
        game.game_state["sheriff"] = None
        game.game_state["public_history"].append("【警长竞选】无人投票，警徽流失。")
        return

    mx = max(count.values())
    top = [pid for pid, c in count.items() if c == mx]
    if len(top) != 1:
        print(f"⚖️ 警长竞选平票（玩家{top}），警徽流失，本局无警长。")
        game.game_state["sheriff"] = None
        game.game_state["public_history"].append(f"【警长竞选】玩家{top}平票，警徽流失。")
        return

    game.game_state["sheriff"] = top[0]
    print(f"\n🎖️ 玩家{top[0]}号当选警长！（投票权计 1.5 票，并决定白天发言方向）")
    game.game_state["public_history"].append(f"【警长竞选】玩家{top[0]}号当选警长。")


def _decide_speak_order(game, host, args, alive_sorted):
    """决定白天发言顺序。
    有警长：警长选择发言方向（警左/警右），从其一侧依次发言，警长最后总结。
    无警长：随机起点 + 随机方向（保持原行为）。"""
    n = len(alive_sorted)
    if n == 0:
        return []
    sheriff_id = game.game_state.get("sheriff")
    sheriff = next((p for p in alive_sorted if p.player_id == sheriff_id), None)
    if sheriff is None:
        start = random.randrange(n)
        direction = random.choice([1, -1])
        return [alive_sorted[(start + direction * k) % n] for k in range(n)]
    # 警长决定发言方向（警左=编号递增方向，警右=编号递减方向）
    if sheriff.is_human:
        ans = input("你是警长，请选择发言方向（1=警左/编号递增, 2=警右/编号递减）: ").strip()
        direction = -1 if ans == "2" else 1
    elif args.dry_run:
        direction = random.choice([1, -1])
    else:
        action = host.get_player_action(
            sheriff.player_id, sheriff.role_name, game.game_state,
            "你是警长，请决定白天发言方向。回复'警左'（编号递增方向开始）或'警右'（编号递减方向开始）。")
        direction = -1 if (action and "警右" in str(action)) else 1
    idx = alive_sorted.index(sheriff)
    # 从警长下一位开始按方向绕一圈，警长最后发言
    order = [alive_sorted[(idx + direction * k) % n] for k in range(1, n)]
    order.append(sheriff)
    dir_text = "警左（编号递增）" if direction == 1 else "警右（编号递减）"
    print(f"🎖️ 警长玩家{sheriff.player_id}号选择发言方向：{dir_text}，自己最后发言。")
    game.game_state["public_history"].append(
        f"警长玩家{sheriff.player_id}号决定发言方向：{dir_text}。")
    return order


def _collect_last_words(game, host, args, player, cause: str = ""):
    """收集出局玩家的遗言并写入公开历史。
    cause 用于提示场景（'vote' 投票放逐 / 'night' 夜晚死亡）。"""
    pid = player.player_id
    if player.is_human:
        print(f"\n💬 玩家{pid}号（你）出局，请留下遗言：")
        speech = input("   你的遗言：").strip()
        speech = speech if speech else "（沉默，不留遗言）"
    elif args.dry_run:
        speech = f"（测试模式）玩家{pid}号没有更多遗言。"
    else:
        scene = "你被白天投票放逐出局" if cause == "vote" else "你出局了"
        prompt = (f"{scene}，现在是你的遗言时间。请以玩家{pid}号的身份留下遗言，"
                  f"可以表明立场、报出信息、给出推理或站边。"
                  f"请简洁发言（80字以内）。")
        speech = host.get_player_action(pid, player.role_name, game.game_state, prompt)
    print(f"   玩家{pid}号遗言：{speech}")
    game.game_state["public_history"].append(f"玩家{pid}号的遗言：{speech}")


def _collect_votes(game, host, args, voters, candidate_ids, pk=False):
    """收集一轮投票，返回 {voter_id: votee_id}。
    voters 为有投票权的玩家，candidate_ids 为可被投票的玩家编号。"""
    results = {}
    for voter in voters:
        choices = [c for c in candidate_ids if c != voter.player_id]
        if not choices:
            continue
        if voter.is_human:
            print(f"可投票的玩家：{choices}")
            user_input = input("你要投票给谁？（输入玩家编号，直接回车弃票）: ")
            if user_input.strip():
                try:
                    v = int(user_input.strip())
                    if v in choices:
                        results[voter.player_id] = v
                        print(f"你投了玩家{v}号")
                    else:
                        print("无效的玩家编号，弃票")
                except ValueError:
                    print("无效输入，弃票")
        elif args.dry_run:
            results[voter.player_id] = random.choice(choices)
        else:
            extra = "（这是平票后的PK投票，只能在平票玩家中选择）" if pk else ""
            vote_action = host.get_player_action(
                voter.player_id, voter.role_name, game.game_state,
                f"现在投票{extra}，可投的玩家为{choices}，请直接说'我投玩家X号'")
            tid = _parse_target_id(vote_action, choices)
            if tid:
                results[voter.player_id] = tid
    return results


def _handle_vote_elimination(game, host, args, player):
    """处理投票出局。返回因猎人开枪连带死亡的玩家编号列表。"""
    extra_deaths = []
    # 愚者被投票出局：翻牌但不死，仅失去投票权
    if player.role_name == "愚者":
        if player.player_id not in game.game_state["fool_revealed"]:
            game.game_state["fool_revealed"].append(player.player_id)
            print(f"🃏 玩家{player.player_id}号翻牌：愚者！愚者不会被投票出局，但从此失去投票权。")
            game.game_state["public_history"].append(
                f"玩家{player.player_id}号被投票时翻牌为愚者，存活但失去投票权。")
        return extra_deaths
    # 正常出局：先留遗言，再处理猎人开枪
    player.die()
    _collect_last_words(game, host, args, player, cause="vote")
    if player.role_name == "猎人":
        extra_deaths += _trigger_hunter_shot(game, host, args, player)
    # 出局者若是警长，移交/撕毁警徽
    _handle_sheriff_death(game, host, args, player)
    return extra_deaths


def _apply_night_action(game, player_id: int, action: str):
    """解析AI的夜晚行动文本并应用到游戏（用于预言家/女巫）"""
    if not action or str(action).startswith("[API错误"):
        return
    # 女巫的救/毒
    if "救" in action or "毒" in action:
        game.process_night_action(player_id, action)
        return
    # 预言家查验：提取编号
    valid = [p.player_id for p in game.get_alive_players()]
    tid = _parse_target_id(action, valid)
    if tid:
        game.process_night_action(player_id, str(tid))


def _show_night_private_recap(game, human):
    """夜晚开始时，向存活的人类玩家展示与自身角色相关的私密记忆，
    解决玩家（尤其狼人）记不住此前夜晚行动的问题。输出进入网页右侧私密看板。"""
    if not human or not human.is_alive:
        return
    gs = game.game_state
    role = human.role_name
    if role == "狼人":
        mates = [p.player_id for p in game.players
                 if p.role_name == "狼人" and p.player_id != human.player_id]
        if mates:
            print("🐺 你的私密信息｜狼队友：" + "、".join(f"玩家{m}号" for m in mates))
        else:
            print("🐺 你的私密信息｜你是本局唯一的狼人。")
        kills = []
        for e in gs.get("night_log", []):
            t = e.get("werewolf_target")
            kills.append(f"第{e['day']}夜{'空刀' if not t else f'刀了玩家{t}号'}")
        if kills:
            print("🐺 你的私密信息｜狼队历史刀口：" + "、".join(kills))
    elif role == "预言家":
        mine = [(d, tid, res) for (d, sid, tid, res) in gs.get("seer_check_log", [])
                if sid == human.player_id]
        if mine:
            print("🔮 你的私密信息｜历史查验：" +
                  "、".join(f"第{d}夜玩家{tid}号→{res}" for d, tid, res in mine))
        else:
            print("🔮 你的私密信息｜你还没有查验过任何人。")
    elif role == "女巫":
        wi = gs.get("witch_info", {}) or {}
        healed = wi.get("healed", [])
        poisoned = wi.get("poisoned", [])
        heal_txt = (f"已用（第{healed[0][0]}晚救玩家{healed[0][1]}号）" if healed else "未用")
        poison_txt = (f"已用（第{poisoned[0][0]}晚毒玩家{poisoned[0][1]}号）" if poisoned else "未用")
        print(f"🧪 你的私密信息｜解药：{heal_txt}；毒药：{poison_txt}")


def main():
    parser = argparse.ArgumentParser(description="AI狼人杀游戏")
    parser.add_argument("-n", "--players", type=int, default=5,
                        choices=sorted(ROLE_CONFIGS.keys()),
                        help=f"玩家人数（可选：{sorted(ROLE_CONFIGS.keys())}，默认：5）")
    parser.add_argument("-p", "--player-name", type=str, default="玩家",
                        help="玩家名称（默认：玩家）")
    parser.add_argument("-r", "--role", type=str, 
                        choices=["werewolf", "villager", "seer", "witch", "hunter", "fool"],
                        help="指定角色（不指定则随机分配）")
    parser.add_argument("--api-key", type=str, default="",
                        help="API密钥（可选，也可通过环境变量 API_KEY 设置）")
    parser.add_argument("--api-base", type=str, default="",
                        help="API基础URL（可选，也可通过环境变量 OPENAI_API_BASE 设置）")
    parser.add_argument("--model", type=str, default=None,
                        help="模型名称（默认：使用config.py中的配置）")
    parser.add_argument("--dry-run", action="store_true",
                        help="测试模式，不调用API")
    parser.add_argument("--sheriff", dest="enable_sheriff", action="store_true", default=None,
                        help="本局启用警长竞选（默认取 config.py 的 enable_sheriff）")
    parser.add_argument("--no-sheriff", dest="enable_sheriff", action="store_false",
                        help="本局关闭警长竞选")
    args = parser.parse_args()

    # 警长开关：命令行未指定（None）时取配置默认值
    enable_sheriff = (GAME_RULES.get("enable_sheriff", False)
                      if args.enable_sheriff is None else args.enable_sheriff)

    # 校验：指定的角色必须存在于该人数的板子中，否则报错退出
    role_cn = {"werewolf": "狼人", "villager": "村民", "seer": "预言家",
               "witch": "女巫", "hunter": "猎人", "fool": "愚者"}
    board = ROLE_CONFIGS.get(args.players, {})
    if args.role and board.get(args.role, 0) <= 0:
        available = [role_cn.get(k, k) for k, v in board.items() if v > 0]
        print(f"错误：{args.players}人板子中没有「{role_cn.get(args.role, args.role)}」这个角色。")
        print(f"该板子可选角色：{'、'.join(available)}")
        return
    
    # 更新LLM配置
    if args.api_key:
        LLM_CONFIG["api_key"] = args.api_key
    if args.api_base:
        LLM_CONFIG["api_base"] = args.api_base
    if args.model:
        LLM_CONFIG["model_name"] = args.model
    
    print(f"欢迎来到AI狼人杀游戏！")
    print(f"玩家人数：{args.players}")
    print(f"玩家名称：{args.player_name}")
    if args.role:
        print(f"你的角色：{args.role}")
    print(f"模型：{LLM_CONFIG['model_name']}")
    print(f"警长竞选：{'开启' if enable_sheriff else '关闭'}")
    print()
    
    # 创建游戏
    game = Game(player_count=args.players)
    game.game_state["enable_sheriff"] = enable_sheriff
    
    # 添加玩家：随机决定人类玩家的编号
    human_id = random.randint(1, args.players)
    for i in range(1, args.players + 1):
        if i == human_id:
            game.add_player(player_id=i, name=args.player_name, role=args.role, is_human=True)
        else:
            game.add_player(player_id=i, name=f"AI玩家{i}")
    
    # 随机分配角色
    game.assign_roles_randomly()
    
    # 显示游戏信息
    print("角色分配完成！")
    for player in game.players:
        if player.is_human:
            print(f"\n你是玩家{player.player_id}号")
            print(f"你的角色是：{player.role_name}")
            print(f"角色描述：{player.get_role_description()}")
    print()
    
    # 创建主持人
    host = GameHost(game, LLM_CONFIG)
    
    # 检查API配置
    client = get_llm_client(LLM_CONFIG)
    if args.dry_run or client is None:
        print("测试模式：不调用真实API")
        print()
    
    # 开始游戏
    game.start_game()
    
    # 游戏主循环
    while not game.game_state["game_over"]:
        phase = game.game_state["phase"]
        
        if phase == "night":
            print(f"\n=== 第{game.game_state['day_count']}夜 ===")
            print("🌙 天黑请闭眼...")
            
            # 每夜开始重置临时状态（不清空预言家查验记忆）
            game.reset_night_state()
            
            human = game.human_player
            human_role = human.role_name if human and human.is_alive else None
            roles_config = game.game_state.get("roles_config", {})

            # 向人类玩家展示与身份相关的私密记忆（狼队友/历史刀口、查验流水、用药状态）
            _show_night_private_recap(game, human)

            # 1. 狼人行动（口令所有人可见，有效信息仅狼人本人可见）
            if roles_config.get("werewolf", 0) > 0:
                print("\n🐺 狼人请睁眼，请选择今晚要袭击的目标...")
                _decide_werewolf_kill(game, host, args, human)
                print("🐺 狼人请闭眼。")
            
            # 2. 预言家行动
            if roles_config.get("seer", 0) > 0:
                print("\n🔮 预言家请睁眼，请选择今晚要查验的玩家...")
                seer = next((p for p in game.get_alive_players() if p.role_name == "预言家"), None)
                if human_role == "预言家":
                    targets = [p.player_id for p in game.get_alive_players() if p.player_id != human.player_id]
                    print(f"   （可查验的玩家：{targets}）")
                    user_input = input("   你要查验谁？（输入玩家编号）: ")
                    try:
                        target_id = int(user_input.strip())
                        result = game.process_night_action(human.player_id, str(target_id))
                        if "message" in result:
                            print(f"   查验结果：{result['message']}")
                        elif "error" in result:
                            print(f"   {result['error']}")
                    except ValueError:
                        print("   无效输入，本回合不查验")
                elif seer:
                    # AI预言家查验（静默执行）
                    if args.dry_run:
                        targets = [p.player_id for p in game.get_alive_players() if p.player_id != seer.player_id]
                        if targets:
                            game.process_night_action(seer.player_id, str(random.choice(targets)))
                    else:
                        action = host.get_player_action(seer.player_id, seer.role_name, game.game_state)
                        _apply_night_action(game, seer.player_id, action)
                print("🔮 预言家请闭眼。")
            
            # 3. 女巫行动（此时狼刀目标已确定但尚未结算，女巫可救/毒）
            if roles_config.get("witch", 0) > 0:
                print("\n🧪 女巫请睁眼...")
                witch = next((p for p in game.get_alive_players() if p.role_name == "女巫"), None)
                if human_role == "女巫":
                    target = game.game_state.get("werewolf_target")
                    has_heal = getattr(human, 'has_heal_potion', True)
                    # 女巫每晚都会被告知今晚的刀口（与解药是否还在无关）
                    if target:
                        print(f"   （今晚玩家{target}号被狼人袭击了）")
                    else:
                        print(f"   （今晚没有人被狼人袭击）")
                    print(f"   （解药：{'可用' if has_heal else '已用'}，"
                          f"毒药：{'可用' if getattr(human, 'has_poison_potion', True) else '已用'}）")
                    user_input = input("   你的行动？（救 / 毒X / 跳过）: ")
                    if user_input.strip() and "跳过" not in user_input:
                        result = game.process_night_action(human.player_id, user_input.strip())
                        msg = result.get("message") or result.get("error")
                        if msg:
                            print(f"   {msg}")
                elif witch:
                    # AI女巫行动（静默执行）
                    if not args.dry_run:
                        action = host.get_player_action(witch.player_id, witch.role_name, game.game_state)
                        _apply_night_action(game, witch.player_id, action)
                print("🧪 女巫请闭眼。")
            
            print("\n🌙 天亮了...")
            # 结算夜晚（执行狼刀/毒药，得出死亡名单）。
            # 注意：夜死猎人的开枪、死讯公布、遗言都移到白天阶段处理，
            # 以保证流程顺序（先公布死讯再开枪）与公开日志顺序正确。
            game.execute_night_actions()
            game.game_state["phase"] = "day"
            game._update_players_state()
            game.check_game_over()
            
        elif phase == "day":
            day_count = game.game_state['day_count']
            print(f"\n=== 第{day_count}天 ===")

            # 首日警长竞选：按标准流程在公布昨夜死讯之前进行（本局启用时）
            if (day_count == 1 and game.game_state.get("enable_sheriff", False)
                    and game.game_state.get("sheriff") is None):
                _run_sheriff_election(game, host, args)

            death_raw = game.game_state.get("last_night_death", "无")
            # 把编号格式化为可读文本，避免"3"被误解为"3人"
            import re as _re
            _nums = _re.findall(r'\d+', str(death_raw))
            if not _nums or death_raw == "无":
                death_info = "平安夜，无人死亡"
            else:
                death_info = "、".join(f"玩家{n}号" for n in _nums)
            
            # 记录昨夜结果到公开历史
            game.game_state["public_history"].append(f"【第{day_count}天天亮】{death_info}。")
            
            # 主持人开场：固定文案，不由 AI 自由发挥
            # （AI 常随口指定"从X号开始发言"，却与实际发言顺序不符，故改为确定文本，
            #   且不在此处宣布发言顺序——真实顺序由随后的"📢 本轮发言顺序"给出）
            alive_ids = [p.player_id for p in
                         sorted(game.get_alive_players(), key=lambda x: x.player_id)]
            alive_text = "、".join(f"玩家{i}号" for i in alive_ids)
            death_clause = (death_info if death_info == "平安夜，无人死亡"
                            else f"昨夜出局：{death_info}")
            day_msg = (f"第{day_count}天天亮了。{death_clause}。"
                       f"当前存活{len(alive_ids)}人：{alive_text}。"
                       f"进入白天讨论阶段，请存活玩家依次发言，全部发言结束后进入投票。")
            print(f"主持人：{day_msg}\n")
            
            # 遗言 + 夜死猎人开枪 + 警长移交（均在死讯公布之后进行）
            night_deaths = game.game_state.get("night_deaths", [])
            last_words_done = False
            for _pid, _cause in list(night_deaths):
                dead_player = next((p for p in game.players if p.player_id == _pid), None)
                if dead_player is None:
                    continue
                is_hunter_shot = (dead_player.role_name == "猎人" and _cause == "werewolf")
                # 首夜死者按标准规则可留遗言；夜死猎人无论第几天都先留遗言再开枪
                if day_count == 1 or is_hunter_shot:
                    _collect_last_words(game, host, args, dead_player, cause="night")
                    last_words_done = True
                # 夜死猎人翻牌开枪（带着白天信息，且在死讯公布之后）
                if is_hunter_shot:
                    extra = _trigger_hunter_shot(game, host, args, dead_player)
                    for e in extra:
                        if e not in game.game_state["last_night_death"]:
                            game.game_state["last_night_death"].append(e)
                    game._update_players_state()
                # 夜死者若是警长，移交/撕毁警徽
                _handle_sheriff_death(game, host, args, dead_player)
            if last_words_done:
                print()

            # 猎人夜间开枪可能直接结束游戏
            game.check_game_over()
            if game.game_state["game_over"]:
                print("\n" + "="*50)
                continue

            # 决定发言顺序：有警长由警长定方向并最后发言，否则随机起点+随机方向
            alive_sorted = sorted(game.get_alive_players(), key=lambda p: p.player_id)
            speak_order = _decide_speak_order(game, host, args, alive_sorted)
            order_ids = [p.player_id for p in speak_order]
            print(f"📢 本轮发言顺序：{' → '.join(f'玩家{i}号' for i in order_ids)}\n")
            
            for player in speak_order:
                if player.is_human:
                    print(f"\n轮到你（玩家{player.player_id}号）发言了！")
                    user_input = input("你说：")
                    speech = user_input.strip() if user_input.strip() else "（沉默，不发言）"
                    print(f"玩家{player.player_id}号：{speech}")
                else:
                    if args.dry_run:
                        speech = f"（测试模式）我是玩家{player.player_id}号，暂时没有更多信息。"
                    else:
                        speech = host.get_player_action(player.player_id, player.role_name, game.game_state)
                    print(f"玩家{player.player_id}号：{speech}")
                # 把发言写入公开历史，供后续发言的玩家参考
                game.game_state["public_history"].append(
                    f"第{day_count}天讨论 - 玩家{player.player_id}号说：{speech}")
            
            game.next_phase()
            
        elif phase == "voting":
            print("\n--- 投票阶段 ---")
            alive_players = game.get_alive_players()
            valid_ids = [p.player_id for p in alive_players]
            fool_revealed = game.game_state.get("fool_revealed", [])
            # 已翻牌的愚者失去投票权
            voters = [p for p in alive_players if p.player_id not in fool_revealed]
            day_no = game.game_state['day_count']
            
            # 第一轮投票
            results = _collect_votes(game, host, args, voters, valid_ids)
            _print_vote_results(game, results, "投票结果：")
            
            sheriff_id = game.game_state.get("sheriff")
            vote_count = _tally_votes(results, sheriff_id)
            if sheriff_id is not None and sheriff_id in [v.player_id for v in voters]:
                print(f"（警长玩家{sheriff_id}号的票记 1.5 票）")
            
            eliminated_id = None
            if vote_count:
                max_votes = max(vote_count.values())
                top = [p for p, c in vote_count.items() if c == max_votes]
                if len(top) == 1:
                    eliminated_id = top[0]
                else:
                    # 平票 -> PK：平票玩家依次发言，其余玩家重新投票
                    print(f"\n⚖️ 平票（玩家{top}），进入PK环节，平票玩家依次做最后发言。")
                    game.game_state["public_history"].append(
                        f"【第{day_no}天投票】玩家{top}平票，进入PK。")
                    for pid in top:
                        pk_player = next((p for p in game.players if p.player_id == pid), None)
                        if pk_player is None:
                            continue
                        if pk_player.is_human:
                            print(f"\n轮到你（玩家{pid}号）做PK发言：")
                            sp = input("你说：").strip() or "（沉默）"
                        elif args.dry_run:
                            sp = f"（测试模式）玩家{pid}号的PK发言。"
                        else:
                            sp = host.get_player_action(
                                pid, pk_player.role_name, game.game_state,
                                f"你（玩家{pid}号）与他人平票进入PK，请做最后的拉票发言争取活下来，简洁发言（50字以内）。")
                        print(f"玩家{pid}号（PK发言）：{sp}")
                        game.game_state["public_history"].append(
                            f"第{day_no}天PK发言 - 玩家{pid}号说：{sp}")
                    
                    # PK重投：平票玩家不参与投票，候选人仅为平票玩家
                    pk_voters = [p for p in voters if p.player_id not in top]
                    pk_results = _collect_votes(game, host, args, pk_voters, top, pk=True)
                    _print_vote_results(game, pk_results, "PK投票结果：")
                    pk_count = _tally_votes(pk_results, sheriff_id)
                    if pk_count:
                        pk_max = max(pk_count.values())
                        pk_top = [p for p, c in pk_count.items() if c == pk_max]
                        if len(pk_top) == 1:
                            eliminated_id = pk_top[0]
                        else:
                            print("\n⚖️ PK再次平票，本轮无人出局。")
                            game.game_state["public_history"].append(
                                f"【第{day_no}天投票】PK再次平票，无人出局。")
                    else:
                        print("\nPK无人投票，本轮无人出局。")
            
            if eliminated_id is not None:
                eliminated_player = next((p for p in game.players if p.player_id == eliminated_id), None)
                if eliminated_player:
                    print(f"\n玩家{eliminated_id}号 得票最多，被放逐出局")
                    game.game_state["public_history"].append(
                        f"【第{day_no}天投票】玩家{eliminated_id}号得票最多被放逐。")
                    # 处理出局（含愚者翻牌、遗言、猎人开枪）
                    _handle_vote_elimination(game, host, args, eliminated_player)
            
            # 重置投票状态
            game.game_state["voting_results"] = {}
            game._update_players_state()
            
            game.check_game_over()
            if not game.game_state["game_over"]:
                game.next_phase()
        
        print("\n" + "="*50)
    
    # 游戏结束
    print("\n=== 游戏结束 ===")
    print(f"胜利方：{game.game_state['winner']}")
    
    # 显示所有玩家角色
    print("\n玩家角色揭晓：")
    for player in game.players:
        status = "存活" if player.is_alive else "出局"
        role = player.role_name
        human_mark = " (你)" if player.is_human else ""
        print(f"玩家{player.player_id}：{role}{human_mark} - {status}")

    # AI 赛后复盘（重点点评人类玩家，便于提升）
    print("\n=== 🧠 AI 赛后复盘 ===")
    if args.dry_run or client is None:
        print("（测试模式：未调用 AI，跳过复盘）")
    else:
        try:
            print("（正在生成赛后复盘，请稍候…）")
            review = host.get_game_review(game.game_state, game.players, game.human_player)
            if review and not review.startswith("[API错误"):
                print(review)
            else:
                print(f"（复盘生成失败：{review or '返回为空'}）")
        except Exception as e:  # noqa: BLE001
            print(f"（复盘生成失败：{e}）")


if __name__ == "__main__":
    main()
