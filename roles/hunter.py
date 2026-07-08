"""
猎人角色
被击杀或投票出局时可以开枪带走一名玩家
"""


from .base import Role


class Hunter(Role):
    """猎人角色"""
    
    def __init__(self, player_id: int, name: str):
        super().__init__(player_id, name)
        self.role_name = "猎人"
        self.has_shot = False
    
    def get_role_description(self) -> str:
        return """你是一名猎人。
你的目标是帮助好人阵营获胜。
当你被击杀或投票出局时，你可以选择开枪带走一名玩家。
请谨慎选择你的目标，在关键时刻为团队清除隐患。
"""