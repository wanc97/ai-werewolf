"""
角色基类
所有角色都应继承此类
"""

from abc import ABC, abstractmethod


class Role(ABC):
    """角色基类"""
    
    def __init__(self, player_id: int, name: str):
        self.player_id = player_id
        self.name = name
        self.is_alive = True
        self.special_uses = {}
        self.role_name = "未知"
    
    @abstractmethod
    def get_role_description(self) -> str:
        pass
    
    def die(self):
        self.is_alive = False
    
    def use_special(self, action: str):
        if action not in self.special_uses:
            self.special_uses[action] = 0
        self.special_uses[action] += 1
    
    def can_use_special(self, action: str, limit: int = 1) -> bool:
        return self.special_uses.get(action, 0) < limit
    
    def to_dict(self) -> dict:
        return {
            "player_id": self.player_id,
            "name": self.name,
            "role_name": self.role_name,
            "is_alive": self.is_alive,
            "special_uses": self.special_uses
        }


class Werewolf(Role):
    """狼人角色"""
    
    def __init__(self, player_id: int, name: str):
        super().__init__(player_id, name)
        self.role_name = "狼人"
    
    def get_role_description(self) -> str:
        return """你是一名狼人。
你的目标是与队友合作，在白天隐藏自己的身份，并在夜晚与其他狼人一起击杀村民。
你可以在每晚与狼人队友讨论并选择一名玩家击杀。
如果你的身份被揭示，你将失去优势。
"""