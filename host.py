"""
游戏主持人（AI）
负责引导游戏流程，协调所有AI玩家
"""

from typing import List, Dict, Optional
from config import LLM_CONFIG
from llm import get_llm_client, call_llm
from game import Game


class GameHost:
    """游戏主持类"""
    
    def __init__(self, game: Game, config: dict = None):
        self.game = game
        self.config = config or LLM_CONFIG
        self.llm_client = get_llm_client(self.config)
        # 每个玩家单独的对话历史
        self.player_histories: Dict[int, list] = {}
    
    def _init_player_history(self, player_id: int):
        """初始化玩家对话历史"""
        if player_id not in self.player_histories:
            self.player_histories[player_id] = []
    
    def _format_death_info(self, last_night_death) -> str:
        """把昨夜死亡信息格式化为明确的文本，避免AI把玩家编号误解为人数"""
        import re
        if not last_night_death or last_night_death == "无":
            return "昨夜是平安夜，无人死亡"
        nums = re.findall(r'\d+', str(last_night_death))
        if not nums:
            return "昨夜是平安夜，无人死亡"
        players = "、".join(f"玩家{n}号" for n in nums)
        return f"昨夜被淘汰的是：{players}"
    
    def _build_werewolf_team_info(self, player_id: int, role_name: str, total_players: list) -> str:
        """为狼人构建队友信息（狼人首夜应互相确认身份）"""
        if role_name != "狼人":
            return ""
        teammates = [p["player_id"] for p in total_players
                     if p.get("role_name") == "狼人" and p["player_id"] != player_id]
        if teammates:
            mates = "、".join(f"玩家{t}号" for t in teammates)
            return (f"\n【狼队机密】你的狼人队友是：{mates}。"
                    f"你们是一伙的，目标一致：白天要互相打掩护、绝不投票或查杀自己的队友，"
                    f"夜晚共同商量击杀目标。不要在公开发言中暴露队友或自己的狼人身份。\n")
        return "\n【狼队机密】你是本局唯一的狼人，没有队友。\n"

    def _build_private_info(self, player_id: int, role_name: str, game_state: dict) -> str:
        """构建仅该玩家可见的私密信息。
        预言家：查验结果；女巫：药水状态与用药历史；愚者：翻牌失权提示。"""
        parts = []
        if role_name == "狼人":
            kills = []
            for e in game_state.get("night_log", []):
                t = e.get("werewolf_target")
                kills.append(f"第{e['day']}夜{'空刀' if not t else f'刀了玩家{t}号'}")
            if kills:
                parts.append("狼队历史刀口：" + "、".join(kills))
        if role_name == "预言家":
            my_checked = game_state.get("checked_info", {}).get(player_id, {})
            if my_checked:
                parts.append("你的查验结果——" +
                             "、".join(f"玩家{tid}号是{res}" for tid, res in my_checked.items()))
            else:
                parts.append("你还没有查验过任何人")
        elif role_name == "女巫":
            wi = game_state.get("witch_info", {}) or {}
            healed = wi.get("healed", [])
            poisoned = wi.get("poisoned", [])
            if healed:
                d, t = healed[0]
                parts.append(f"解药：已用（第{d}晚救了玩家{t}号）")
            else:
                parts.append("解药：未使用（仍可用）")
            if poisoned:
                d, t = poisoned[0]
                parts.append(f"毒药：已用（第{d}晚毒了玩家{t}号）")
            else:
                parts.append("毒药：未使用（仍可用）")
        if role_name == "愚者" and player_id in game_state.get("fool_revealed", []):
            parts.append("你已被投票翻牌为愚者：免疫放逐、不会被票出局，"
                         "但已失去投票权，仍可正常发言")
        return "；".join(parts) if parts else "暂无"

    def _build_system_prompt(self, player_id: int, role_name: str, game_state: dict) -> str:
        """构建玩家系统提示词"""
        roles_config = game_state.get("roles_config", {})
        total_players = game_state.get("players", [])
        alive_count = sum(1 for p in total_players if p.get("is_alive", False))
        day_count = game_state.get("day_count", 1)
        public_history = game_state.get("public_history", [])

        # 仅取该玩家自己的私密信息（按角色与玩家隔离）
        private_info = self._build_private_info(player_id, role_name, game_state)

        # 本局板子配置（开局所有玩家都知道，用于推理还剩几狼几神）
        role_cn = {"werewolf": "狼人", "villager": "村民", "seer": "预言家",
                   "witch": "女巫", "hunter": "猎人", "fool": "愚者"}
        if roles_config:
            board_text = ("、".join(f"{role_cn.get(k, k)}×{v}"
                                    for k, v in roles_config.items() if v > 0)
                          + f"，共{sum(roles_config.values())}人")
        else:
            board_text = "未知"
        
        # 构建公开对局记录文本
        if public_history:
            history_text = "\n".join(public_history)
        else:
            history_text = "（游戏刚开始，目前还没有任何发言或事件，不要编造任何人说过的话）"
        
        system_prompt = f"""你是玩家{player_id}号，你的角色是{role_name}。

【重要】你是玩家{player_id}号，在讨论中只说自己是玩家{player_id}号。
{self._build_werewolf_team_info(player_id, role_name, total_players)}

【严格要求】只能根据下面"对局公开记录"中真实发生的内容进行推理和发言。
绝对不要编造、虚构任何没有在记录中出现过的发言、事件或"昨天的表现"。
如果是第一天第一轮讨论，大家都还没有历史发言，不要假设别人之前说过什么。

你的目标与策略参考（请根据当前局势自行判断最优行动）：
- 如果你是狼人：隐藏身份，白天伪装好人。你可以低调潜水、积极发言引导方向、或悍跳预言家搅局——视局势而定。【绝对禁止】在任何情况下承认自己是狼人或主动自爆身份，即使你认为已经被看穿，也要坚持否认并试图反咬其他人。只要你没被投出去，就还有赢的可能。
- 如果你是村民：通过发言内容和投票行为分析谁可能是狼人。对于跳身份报验的玩家，结合其逻辑是否自洽、验人结果是否合理来判断可信度，既不要盲目相信也不要无理由否定。
- 如果你是预言家：你的核心资源是查验信息。你可以跳身份公开报验带节奏，也可以暂时潜水积累信息。查到狼人时报出来通常价值大；但如果局面对你不利或有被集火风险，暂时隐忍也是选项。根据场上信息量和局势判断。
- 如果你是女巫：你掌握刀口信息和药水。可以跳身份报刀口辅助推理，也可以潜水保命等待毒杀时机。好人缺信息时主动提供信息价值高，局势清晰时保持低调也合理。
- 如果你是猎人：开枪技能是威慑和保险。被强烈怀疑时可以考虑亮身份自保，也可以选择不暴露。视场上形势决定。

当前游戏信息：
- 现在是第{day_count}天
- 本局板子配置（开局所有人都知道）：{board_text}
- 总玩家数：{len(total_players)}
- 当前存活：{alive_count}人
- 存活玩家：{[f"玩家{p['player_id']}号" for p in total_players if p.get("is_alive", False)]}
- {self._format_death_info(game_state.get("last_night_death"))}
- 你已掌握的私密信息（仅你自己知道，其他人看不到。这是你做推理和决策的依据，但不代表你必须在发言中公开这些内容——是否透露、何时透露由你根据策略自行判断）：{private_info}

===== 对局公开记录（所有玩家都能看到的真实历史）=====
{history_text}
==================================================

【发言要求】
- 用中文简洁回复（80字以内）
- 只基于上面真实记录推理，不要编造
- 根据你的角色和当前局势自行决定发言策略（是否跳身份、站谁、质疑谁）
- 你的发言要逻辑自洽：如果你选择不公开身份，就不要在同一段话里暴露私密信息；如果你选择跳身份，就用确定的口吻，不要一边猜测一边自报
- 投票时直接说"我投玩家X号"
"""
        return system_prompt
    
    def get_player_action(self, player_id: int, role_name: str, game_state: dict, 
                         user_action: str = None) -> str:
        """获取AI玩家的行动"""
        self._init_player_history(player_id)
        player_history = self.player_histories[player_id]
        
        # 获取系统提示词
        system_prompt = self._build_system_prompt(player_id, role_name, game_state)
        
        # 构建用户消息
        if user_action:
            user_message = user_action
        elif game_state["phase"] == "night":
            # 夜晚行动时给出更明确的指令
            alive_ids = [p["player_id"] for p in game_state.get("players", []) 
                        if p.get("is_alive", False) and p["player_id"] != player_id]
            if role_name == "狼人":
                all_alive_ids = [p["player_id"] for p in game_state.get("players", [])
                                 if p.get("is_alive", False)]
                user_message = (f"现在是夜晚，你是狼人。今晚可对以下任一存活玩家下刀：{all_alive_ids}"
                                f"（也可以自刀骗药，或选择空刀不杀人）。"
                                f"回复'击杀玩家X'（X为编号），或回复'空刀'。")
            elif role_name == "预言家":
                # 排除已查验过的玩家，避免重复查验
                checked = set(game_state.get("checked_info", {}).get(player_id, {}).keys())
                seer_targets = [pid for pid in alive_ids if pid not in checked]
                if not seer_targets:
                    seer_targets = alive_ids
                user_message = f"现在是夜晚，你是预言家。请从以下尚未查验过的存活玩家中选择一个查验目标：{seer_targets}。只需回复'查验玩家X'（X为编号）。"
            elif role_name == "女巫":
                witch_obj = next((p for p in self.game.players if p.player_id == player_id), None)
                has_heal = getattr(witch_obj, "has_heal_potion", False)
                has_poison = getattr(witch_obj, "has_poison_potion", False)
                werewolf_target = game_state.get("werewolf_target", None)
                # 女巫每晚都会被告知今晚的刀口（与解药是否还在无关），以便决定是否用毒
                if werewolf_target:
                    attacked = f"今晚玩家{werewolf_target}号被狼人袭击了"
                else:
                    attacked = "今晚没有人被狼人袭击"
                options = []
                if has_heal and werewolf_target:
                    options.append("回复'救'（用解药救被袭击的人）")
                if has_poison:
                    options.append("回复'毒X'（用毒药毒玩家X号）")
                options.append("回复'跳过'")
                # 自救规则：仅第一晚可用解药救自己
                heal_self = "解药仅第一晚可以救自己" if game_state.get("day_count", 1) == 1 \
                    else "解药现在不能救自己"
                user_message = (f"现在是夜晚，你是女巫。{attacked}。"
                                f"你可以：{' / '.join(options)}。"
                                f"注意：{heal_self}，且同一晚最多只能用一瓶药，请简短回复。")
            else:
                user_message = "现在是夜晚，你没有夜间行动，请等待天亮。"
        elif game_state["phase"] == "voting":
            alive_ids = [p["player_id"] for p in game_state.get("players", []) 
                        if p.get("is_alive", False) and p["player_id"] != player_id]
            user_message = f"现在是投票阶段。请从以下存活玩家中选择一个投票目标：{alive_ids}。只需回复'我投玩家X'（X为编号）。"
        else:
            user_message = "现在是白天讨论阶段。请发表你对当前局势的看法，根据你的角色和局势自行决定策略。请简洁发言（80字以内）。"
        
        # 调用LLM
        if self.llm_client:
            response = self.llm_client.call_with_history(
                system_prompt, 
                user_message, 
                player_history.copy()
            )
            # 更新玩家对话历史
            player_history.append({"role": "user", "content": user_message})
            player_history.append({"role": "assistant", "content": response})
            return response
        else:
            return "等待玩家行动..."
    
    def get_host_response(self, phase: str, game_state: dict, 
                         conversation_history: list = None) -> str:
        """获取主持人回应"""
        system_prompt = """你是一名专业的狼人杀游戏主持人。

你的职责：
1. 引导游戏流程，说明当前阶段
2. 提供存活玩家列表
3. 询问当前行动玩家的操作
4. 宣布结果并推进游戏

规则：
- 使用中文与玩家交流
- 保持中立
- 清晰描述状态
- 在夜晚阶段只与相关角色对话
- 在白天阶段让所有存活玩家发言
"""
        
        total_players = game_state.get("players", [])
        alive_players = [f"玩家{p['player_id']}号" for p in total_players if p.get("is_alive", False)]
        alive_count = len(alive_players)
        
        user_prompt = f"""当前阶段：{phase}
总玩家数：{len(total_players)}
存活玩家：{alive_players}（共{alive_count}人）
{self._format_death_info(game_state.get("last_night_death"))}
"""
        
        if self.llm_client:
            response = self.llm_client.call_with_history(
                system_prompt,
                user_prompt,
                conversation_history
            )
            return response
        else:
            return f"当前阶段：{phase}"
    
    @staticmethod
    def _build_night_facts(game_state: dict, role_of: dict) -> str:
        """把逐夜上帝视角事实整理成可读文本，供复盘作为客观依据。"""
        cause_cn = {"werewolf": "狼刀", "poison": "毒杀"}

        def who(pid):
            r = role_of.get(pid)
            return f"玩家{pid}号（{r}）" if r else f"玩家{pid}号"

        night_log = game_state.get("night_log", [])
        seer_log = game_state.get("seer_check_log", [])
        if not night_log:
            return "（本局没有夜晚行动记录）"

        lines = []
        for e in night_log:
            day = e.get("day")
            segs = []
            wt = e.get("werewolf_target")
            segs.append("狼队空刀" if not wt else f"狼队击杀{who(wt)}")
            heal = e.get("witch_heal")
            if heal:
                segs.append(f"女巫用解药救了{who(heal)}")
            poison = e.get("witch_poison")
            if poison:
                segs.append(f"女巫用毒药毒了{who(poison)}")
            # 当晚预言家查验
            for (d, sid, tid, res) in seer_log:
                if d == day:
                    segs.append(f"预言家（玩家{sid}号）查验{who(tid)}→{res}")
            deaths = e.get("deaths", [])
            if deaths:
                dtext = "、".join(f"{who(pid)}（{cause_cn.get(c, c)}）" for pid, c in deaths)
                segs.append(f"当晚死亡：{dtext}")
            else:
                segs.append("当晚无人死亡（平安夜）")
            lines.append(f"第{day}夜：" + "；".join(segs) + "。")
        return "\n".join(lines)

    @staticmethod
    def _build_vote_facts(game_state: dict) -> str:
        """把逐轮投票整理成『被投对象 ← 投票人』的可读文本。"""
        vote_log = game_state.get("vote_log", [])
        if not vote_log:
            return "（本局没有投票记录）"
        blocks = []
        for rec in vote_log:
            title = rec.get("title", "投票")
            results = rec.get("results", {}) or {}
            if not results:
                blocks.append(f"{title}（无人投票）")
                continue
            groups = {}
            for voter, votee in results.items():
                groups.setdefault(votee, []).append(voter)
            parts = []
            for votee, voters in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
                vt = "、".join(f"玩家{v}号" for v in sorted(voters))
                parts.append(f"玩家{votee}号←{vt}")
            blocks.append(f"{title}：" + "；".join(parts))
        return "\n".join(blocks)

    def get_game_review(self, game_state: dict, players: list, human_player=None) -> str:
        """生成赛后复盘：战局总览 + 各关键角色表现 + 重点点评人类玩家。"""
        if not self.llm_client:
            return "（未配置 AI 客户端，无法生成复盘）"

        # 角色速查表：编号 -> 真实角色，用于把夜间事实写成可读文本
        role_of = {p.player_id: p.role_name for p in players}

        roster = []
        for p in players:
            mark = "（人类玩家）" if getattr(p, "is_human", False) else ""
            status = "存活" if p.is_alive else "出局"
            roster.append(f"玩家{p.player_id}号{mark}：{p.role_name}，{status}")
        roster_text = "\n".join(roster)
        history_text = "\n".join(game_state.get("public_history", [])) or "（无公开记录）"
        winner = game_state.get("winner", "未知")

        night_facts_text = self._build_night_facts(game_state, role_of)
        vote_facts_text = self._build_vote_facts(game_state)

        human_line = ""
        if human_player is not None:
            human_line = (f"\n本局人类玩家是玩家{human_player.player_id}号，"
                          f"真实身份为{human_player.role_name}。请把第3部分的点评聚焦在这名玩家身上。")

        system_prompt = (
            "你是一名资深的狼人杀复盘教练，擅长从对局记录中分析每个玩家的决策质量。"
            "下面提供的『逐夜事实』和『逐轮投票』是上帝视角的客观真相，务必以它们为准。"
            "你的所有分析必须严格基于这些事实与公开记录，"
            "【严禁】臆测或编造夜间行动、身份、死因或任何未列出的事件；"
            "当事实与玩家发言矛盾时（例如某人悍跳、说谎），要指出这是欺骗而非采信其说法。"
            "点评要具体、客观、可执行，语气专业而友好，目标是帮助玩家提升水平。"
        )
        user_prompt = f"""下面是一局狼人杀的完整信息，请做赛后复盘。

【胜利方】{winner}

【最终身份与存活情况（上帝视角，确定无误）】
{roster_text}

【逐夜事实（上帝视角，确定无误，请以此为准，不要臆测夜间发生了什么）】
{night_facts_text}

【逐轮投票（上帝视角，谁投了谁）】
{vote_facts_text}

【完整对局公开记录（含竞选、白天发言、遗言等；注意其中玩家发言可能含有欺骗）】
{history_text}
{human_line}

请按以下结构用中文输出：
一、战局总览：2-4 句话点出胜负的关键转折点（须与上述事实一致）。
二、关键角色表现：简评狼队、预言家/女巫/猎人等神职、以及好人整体的得失（每条一两句）。
三、【重点】人类玩家点评：
   1) 做得好的地方（结合具体行为）
   2) 明显的失误或可改进之处（结合具体行为）
   3) 给这名玩家的 3 条可执行提升建议
请条理清晰，避免空话套话，不要与上述客观事实冲突。"""

        # 复盘篇幅较长，临时调高 max_tokens 和 timeout
        old_max = getattr(self.llm_client, "max_tokens", 1000)
        old_timeout = getattr(self.llm_client, "timeout", 30)
        try:
            self.llm_client.max_tokens = max(old_max, 4000)
            # 复盘输入长、输出长，给足模型时间
            if hasattr(self.llm_client, "client"):
                self.llm_client.client.timeout = max(old_timeout, 120)
            return self.llm_client.call(system_prompt, user_prompt)
        finally:
            self.llm_client.max_tokens = old_max
            if hasattr(self.llm_client, "client"):
                self.llm_client.client.timeout = old_timeout

    def reset_player_history(self, player_id: int):
        """重置玩家对话历史"""
        if player_id in self.player_histories:
            self.player_histories[player_id] = []
    
    def reset_all_histories(self):
        """重置所有对话历史"""
        self.player_histories = {}
