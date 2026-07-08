"""
女巫角色
拥有一瓶解药和一瓶毒药
"""


from .base import Role


class Witch(Role):
    """女巫角色"""
    
    def __init__(self, player_id: int, name: str):
        super().__init__(player_id, name)
        self.role_name = "女巫"
        self.has_heal_potion = True
        self.has_poison_potion = True
    
    def get_role_description(self) -> str:
        return """你是一名女巫。
你的目标是帮助好人阵营获胜。
你拥有一瓶解药（可以救活昨晚被击杀的玩家，除第一晚外不能救自己）和一瓶毒药（可以毒死一名玩家）。
同一个夜晚你最多只能使用一瓶药（解药和毒药不能在同一晚一起用），每瓶药整局只能用一次。
解药用完后，你将不再得知每晚谁被狼人袭击。
请谨慎使用你的药水，最大化你的作用。
"""