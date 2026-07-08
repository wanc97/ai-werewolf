"""
愚者角色（即"白痴"）
属于好人阵营的神职，被投票放逐时翻牌免死
"""


from .base import Role


class Fool(Role):
    """愚者（白痴）角色"""
    
    def __init__(self, player_id: int, name: str):
        super().__init__(player_id, name)
        self.role_name = "愚者"
        self.revealed = False  # 是否已被投票翻牌
    
    def get_role_description(self) -> str:
        return """你是一名愚者（白痴），属于好人阵营。
你没有夜晚技能，查验结果为"好人"。
特殊机制：当你被白天投票放逐时，你会翻开身份牌免于出局、继续存活，
但从此失去投票权（仍然可以正常发言）。
注意：如果你在夜晚被狼人击杀或被女巫毒死，则正常死亡，翻牌机制不生效。
你的目标和其他好人一样：帮助好人阵营找出并票出所有狼人。
"""