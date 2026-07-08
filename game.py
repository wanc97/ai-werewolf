"""
游戏核心逻辑
管理游戏流程、角色分配、状态追踪
"""

import random
from typing import List, Dict, Optional
from config import ROLE_CONFIGS, LLM_CONFIG, SIDE_KILL_MIN_PLAYERS
from roles.werewolf import Werewolf
from roles.villager import Villager
from roles.seer import Seer
from roles.witch import Witch
from roles.hunter import Hunter
from roles.fool import Fool


class Game:
    """狼人杀游戏类"""
    
    def __init__(self, player_count: int = 5, host_prompt: str = None):
        self.player_count = player_count
        self.players: List = []
        self.human_player = None
        self.game_state = {
            "phase": "setup",
            "day_count": 0,
            "players": [],
            "last_night_death": [],        # 昨夜死亡的玩家编号列表
            "night_deaths": [],            # 昨夜死亡详情 [(player_id, cause)]
            "checked_info": {},            # {seer_id: {target_id: 结果}} 按预言家隔离
            "game_over": False,
            "winner": None,
            "werewolf_target": None,       # 狼人本夜选定的击杀目标
            "witch_heal_target": None,     # 女巫本夜用解药救的人
            "witch_poison_target": None,   # 女巫本夜用毒药毒的人
            "voting_results": {},
            "roles_config": {},
            "public_history": [],
            "fool_revealed": [],           # 已翻牌的愚者编号（失去投票权但存活）
            "sheriff": None,               # 当前警长的玩家编号（无警长时为 None）
            "witch_info": {"healed": [], "poisoned": []},  # 女巫私密用药记录 [(夜数, 目标)]
            "night_log": [],               # 逐夜上帝视角事实 [{day, werewolf_target, witch_heal, witch_poison, deaths}]
            "seer_check_log": [],          # 预言家查验流水 [(夜数, 预言家id, 目标id, 结果)]
            "vote_log": []                 # 逐轮投票流水 [{"title", "results": {voter: votee}}]
        }
        self.host_prompt = host_prompt or self._get_default_host_prompt()
        self._init_role_classes()
    
    def _init_role_classes(self):
        self.role_classes = {
            "werewolf": Werewolf,
            "villager": Villager,
            "seer": Seer,
            "witch": Witch,
            "hunter": Hunter,
            "fool": Fool
        }
    
    def _get_default_host_prompt(self) -> str:
        return """你是一名专业的狼人杀游戏主持人。
你的职责是：
1. 引导游戏流程，从 setup 到 night 再到 day
2. 每轮游戏开始时说明当前阶段和规则
3. 询问当前行动玩家的操作
4. 汇总信息并推进游戏
5. 在游戏结束时宣布胜利方

你需要：
- 使用中文与玩家交流
- 保持中立，不偏向任何一方
- 清晰地描述当前状态
- 提供简洁的指令
- 在夜晚阶段只与相关角色对话
- 在白天阶段让所有存活玩家发言
"""
    
    def add_player(self, player_id: int, name: str, role: str = None, is_human: bool = False):
        role_class = self.role_classes.get(role, Villager)
        player = role_class(player_id, name)
        player.is_human = is_human
        # 标记人类玩家是否显式选择了角色
        player.role_chosen = is_human and role is not None
        
        self.players.append(player)
        self.game_state["players"].append(player.to_dict())
        
        if is_human:
            self.human_player = player
    
    def assign_roles_randomly(self):
        config = ROLE_CONFIGS.get(self.player_count)
        if not config:
            raise ValueError(f"不支持的人数: {self.player_count}")
        
        # 保存角色配置
        self.game_state["roles_config"] = config.copy()
        
        # 构建完整角色池
        roles = []
        for role_name, count in config.items():
            roles.extend([role_name] * count)
        
        # 如果人类玩家已选定角色，从池中移除一个对应角色
        human = next((p for p in self.players if getattr(p, 'is_human', False)), None)
        human_chosen_role = None
        if human is not None:
            # 反查人类玩家当前角色对应的key
            human_role_key = next((k for k, v in self.role_classes.items() 
                                   if isinstance(human, v)), None)
            # 只有当人类玩家是通过 -r 显式指定时才扣除（村民为默认值，需判断是否显式）
            if human_role_key and human_role_key in roles and getattr(human, 'role_chosen', False):
                roles.remove(human_role_key)
                human_chosen_role = human_role_key
        
        random.shuffle(roles)
        
        # 分配给非人类玩家
        ai_players = [p for p in self.players if not getattr(p, 'is_human', False)]
        
        # 如果人类没有显式选角色，则人类也参与随机分配
        if human is not None and human_chosen_role is None:
            targets = self.players
        else:
            targets = ai_players
        
        role_idx = 0
        for i, player in enumerate(self.players):
            if player is human and human_chosen_role is not None:
                # 人类已选角色，保持不变
                self.game_state["players"][i] = player.to_dict()
                continue
            role_name = roles[role_idx]
            role_idx += 1
            role_class = self.role_classes.get(role_name, Villager)
            new_player = role_class(player.player_id, player.name)
            new_player.is_alive = player.is_alive
            new_player.is_human = getattr(player, 'is_human', False)
            if new_player is not None and new_player.is_human:
                self.human_player = new_player
            self.players[i] = new_player
            self.game_state["players"][i] = new_player.to_dict()
    
    def start_game(self):
        self.game_state["phase"] = "night"
        self.game_state["day_count"] = 1
        self._update_players_state()
    
    def _update_players_state(self):
        for i, player in enumerate(self.players):
            self.game_state["players"][i] = player.to_dict()
    
    def get_alive_players(self) -> list:
        return [p for p in self.players if p.is_alive]
    
    def process_night_action(self, player_id: int, action: str):
        player = next((p for p in self.players if p.player_id == player_id), None)
        if not player or not player.is_alive:
            return {"error": "玩家不存在或已死亡"}
        
        if isinstance(player, Werewolf):
            return self._process_werewolf_action(action)
        elif isinstance(player, Seer):
            return self._process_seer_action(player_id, action)
        elif isinstance(player, Witch):
            return self._process_witch_action(player, action)
        else:
            return {"message": "你没有夜晚行动"}
    
    def _process_werewolf_action(self, action: str) -> dict:
        try:
            target_id = int(str(action).strip())
            target = next((p for p in self.players if p.player_id == target_id), None)
            if target and target.is_alive:
                self.game_state["werewolf_target"] = target_id
                return {"message": f"狼队选择击杀玩家{target_id}号"}
            else:
                return {"error": "无效的玩家编号"}
        except ValueError:
            return {"error": "请输入有效的数字编号"}
    
    def _process_seer_action(self, seer_id: int, action: str) -> dict:
        try:
            target_id = int(str(action).strip())
            target = next((p for p in self.players if p.player_id == target_id), None)
            if target and target.is_alive:
                # 根据真实身份返回查验结果（狼人为狼，其余为好人）
                result = "狼人" if isinstance(target, Werewolf) else "好人"
                # 按预言家隔离存储，避免泄露给其他玩家
                self.game_state["checked_info"].setdefault(seer_id, {})[target_id] = result
                # 记录查验流水（含夜数），供夜晚私密回顾与赛后复盘使用
                day = self.game_state.get("day_count", 1)
                self.game_state.setdefault("seer_check_log", []).append(
                    (day, seer_id, target_id, result))
                # 同步记录到预言家自身，避免重复查验
                seer = next((p for p in self.players if p.player_id == seer_id), None)
                if seer is not None and target_id not in getattr(seer, "checked_players", []):
                    seer.checked_players.append(target_id)
                return {"message": f"玩家{target_id}号的身份是：{result}"}
            else:
                return {"error": "无效的玩家编号"}
        except ValueError:
            return {"error": "请输入有效的数字编号"}
    
    def _process_witch_action(self, witch, action: str) -> dict:
        """女巫行动。注意：此时狼刀尚未结算，只记录意图，实际生死在 execute_night_actions 中处理。"""
        action = str(action)
        if "救" in action:
            if not getattr(witch, "has_heal_potion", False):
                return {"error": "解药已经用过了"}
            if self.game_state.get("witch_poison_target"):
                return {"error": "今晚已经用过毒药，同一晚不能再用解药"}
            wt = self.game_state.get("werewolf_target")
            if not wt:
                return {"error": "今晚没有人被袭击，无需用解药"}
            # 女巫不能自救（仅首夜允许自救）
            if wt == witch.player_id and self.game_state.get("day_count", 1) != 1:
                return {"error": "只有第一晚才能用解药救自己"}
            witch.has_heal_potion = False
            self.game_state["witch_heal_target"] = wt
            self.game_state.setdefault("witch_info", {"healed": [], "poisoned": []})
            self.game_state["witch_info"]["healed"].append(
                (self.game_state.get("day_count", 1), wt))
            return {"message": f"你使用解药救了玩家{wt}号"}
        elif "毒" in action:
            if not getattr(witch, "has_poison_potion", False):
                return {"error": "毒药已经用过了"}
            if self.game_state.get("witch_heal_target"):
                return {"error": "今晚已经用过解药，同一晚不能再用毒药"}
            import re
            m = re.search(r'\d+', action)
            if not m:
                return {"error": "请指定要毒杀的玩家编号"}
            target_id = int(m.group())
            target = next((p for p in self.players if p.player_id == target_id), None)
            if target and target.is_alive:
                witch.has_poison_potion = False
                self.game_state["witch_poison_target"] = target_id
                self.game_state.setdefault("witch_info", {"healed": [], "poisoned": []})
                self.game_state["witch_info"]["poisoned"].append(
                    (self.game_state.get("day_count", 1), target_id))
                return {"message": f"你使用毒药毒了玩家{target_id}号"}
            else:
                return {"error": "无效的玩家编号"}
        else:
            return {"message": "你选择不使用药水"}
    
    def execute_night_actions(self):
        """统一结算夜晚行动：狼刀（可被解药挡）+ 女巫毒药。返回死亡详情。"""
        werewolf_target = self.game_state.get("werewolf_target")
        heal_target = self.game_state.get("witch_heal_target")
        poison_target = self.game_state.get("witch_poison_target")
        
        deaths = []  # [(player_id, cause)]
        dead_ids = set()
        
        # 1. 狼人击杀（若被女巫解药所救则免死）
        if werewolf_target and werewolf_target != heal_target:
            victim = next((p for p in self.players if p.player_id == werewolf_target), None)
            if victim and victim.is_alive:
                victim.die()
                deaths.append((werewolf_target, "werewolf"))
                dead_ids.add(werewolf_target)
        
        # 2. 女巫毒药
        if poison_target and poison_target not in dead_ids:
            victim = next((p for p in self.players if p.player_id == poison_target), None)
            if victim and victim.is_alive:
                victim.die()
                deaths.append((poison_target, "poison"))
                dead_ids.add(poison_target)
        
        self.game_state["night_deaths"] = deaths
        self.game_state["last_night_death"] = [d[0] for d in deaths]

        # 记录本夜上帝视角事实（供狼队私密回顾与赛后复盘使用）
        self.game_state.setdefault("night_log", []).append({
            "day": self.game_state.get("day_count", 1),
            "werewolf_target": werewolf_target,   # None 表示空刀
            "witch_heal": heal_target,
            "witch_poison": poison_target,
            "deaths": list(deaths),               # [(player_id, cause)]
        })

        self.check_game_over()
        return deaths
    
    def process_day_discussion(self):
        pass
    
    def process_voting(self):
        pass
    
    def check_game_over(self) -> bool:
        alive = [p for p in self.players if p.is_alive]
        werewolves = [p for p in alive if isinstance(p, Werewolf)]
        # 好人阵营 = 存活的非狼（村民、神职、愚者都算好人方）
        good = [p for p in alive if not isinstance(p, Werewolf)]
        
        # 好人胜利：狼人全部出局
        if len(werewolves) == 0:
            self.game_state["winner"] = "好人阵营"
            self.game_state["game_over"] = True
            return True
        
        # 屠城兜底：狼人数 >= 好人数，好人已无法翻盘
        if len(werewolves) >= len(good):
            self.game_state["winner"] = "狼人阵营"
            self.game_state["game_over"] = True
            return True
        
        # 屠边规则（屠神 / 屠民即狼胜）：仅在大局（默认9人及以上）启用。
        # 5/7 人小局按传统只用屠城判定，否则狼人杀光单边即获胜会让好人过于吃亏。
        if self.player_count < SIDE_KILL_MIN_PLAYERS:
            return False
        
        config = self.game_state.get("roles_config", {})
        # 神职：预言家/女巫/猎人/愚者
        gods = [p for p in alive if isinstance(p, (Seer, Witch, Hunter, Fool))]
        villagers = [p for p in alive if isinstance(p, Villager)]
        has_god_config = any(config.get(r, 0) > 0 for r in ("seer", "witch", "hunter", "fool"))
        has_villager_config = config.get("villager", 0) > 0
        
        if has_god_config and len(gods) == 0:
            self.game_state["winner"] = "狼人阵营（屠神）"
            self.game_state["game_over"] = True
            return True
        if has_villager_config and len(villagers) == 0:
            self.game_state["winner"] = "狼人阵营（屠民）"
            self.game_state["game_over"] = True
            return True
        
        return False
    
    def next_phase(self):
        if self.game_state["phase"] == "night":
            self.execute_night_actions()
            self.game_state["phase"] = "day"
            self._update_players_state()
        elif self.game_state["phase"] == "day":
            self.game_state["phase"] = "voting"
            self._update_players_state()
        elif self.game_state["phase"] == "voting":
            self.game_state["phase"] = "night"
            self.game_state["day_count"] += 1
            self._update_players_state()
    
    def get_game_summary(self) -> dict:
        return {
            "phase": self.game_state["phase"],
            "day_count": self.game_state["day_count"],
            "players": self.game_state["players"],
            "last_night_death": self.game_state["last_night_death"],
            "checked_info": self.game_state.get("checked_info", {})
        }
    
    def reset_night_state(self):
        """每夜开始时重置本夜临时状态。
        注意：不重置 checked_info（预言家的查验记忆需跨夜保留）。"""
        self.game_state["werewolf_target"] = None
        self.game_state["witch_heal_target"] = None
        self.game_state["witch_poison_target"] = None
        self.game_state["night_deaths"] = []
