"""
村民角色
普通玩家，通过讨论和投票找出狼人
"""


from .base import Role


class Villager(Role):
    """村民角色"""
    
    def __init__(self, player_id: int, name: str):
        super().__init__(player_id, name)
        self.role_name = "村民"
    
    def get_role_description(self) -> str:
        return """你是一名村民。
你的目标是通过讨论和投票找出所有狼人并将其处决。
你没有特殊技能，需要通过观察和推理来判断其他玩家的身份。
请积极参与讨论，分析其他玩家的行为和发言。
"""