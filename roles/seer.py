"""
预言家角色
每晚可以查验一名玩家的身份
"""


from .base import Role


class Seer(Role):
    """预言家角色"""
    
    def __init__(self, player_id: int, name: str):
        super().__init__(player_id, name)
        self.role_name = "预言家"
        self.checked_players = []  # 已查验的玩家
    
    def get_role_description(self) -> str:
        return """你是一名预言家。
你的目标是找出所有狼人并帮助好人阵营获胜。
每晚你可以查验一名玩家的身份，得知他们是好人还是狼人。
请谨慎使用你的能力，帮助团队找出狼人。
"""