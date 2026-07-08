"""
游戏配置文件
定义了角色配置、游戏规则等
"""

# 角色配置：每种游戏人数对应的角色组合
ROLE_CONFIGS = {
    5: {
        "werewolf": 1,
        "villager": 2,
        "seer": 1,
        "witch": 1
    },
    6: {
        "werewolf": 2,
        "villager": 2,
        "seer": 1,
        "witch": 1
    },
    7: {
        "werewolf": 2,
        "villager": 3,
        "seer": 1,
        "witch": 1
    },
    9: {
        "werewolf": 3,
        "villager": 3,
        "seer": 1,
        "witch": 1,
        "hunter": 1
    },
    12: {
        "werewolf": 4,
        "villager": 4,
        "seer": 1,
        "witch": 1,
        "hunter": 1,
        "fool": 1
    }
}

# 游戏提示词模板路径
ROLE_PROMPT_TEMPLATES = {
    "werewolf": "roles/werewolf.py",
    "villager": "roles/villager.py",
    "seer": "roles/seer.py",
    "witch": "roles/witch.py",
    "hunter": "roles/hunter.py",
    "fool": "roles/fool.py"
}

# 游戏规则配置
GAME_RULES = {
    "night_time_limit": 60,  # 夜晚思考时间（秒）
    "day_discuss_limit": 300,  # 白天讨论时间（秒）
    "vote_limit": 60,  # 投票时间（秒）
    "enable_witch_poison": True,  # 女巫是否可以使用毒药
    "enable_hunter_shoot": True,  # 猎人是否可以开枪
    "enable_sheriff": False,  # 是否启用警长竞选（可每局通过命令行/网页覆盖）
}

# 屠边规则（屠神/屠民即狼胜）启用的最小玩家数。
# 人数小于该值的小局（如 5/7 人）只用屠城判定，避免好人过于吃亏。
SIDE_KILL_MIN_PLAYERS = 9

# 加载.env文件（如果有）
try:
    from dotenv import load_dotenv
    import os
    load_dotenv(override=False)  # 不覆盖已存在的系统环境变量
except ImportError:
    pass

# AI模型配置
LLM_CONFIG = {
    "llm_type": "openai",  # openai/compat
    "model_name": os.getenv("AI_MODEL_NAME", ""),
    "temperature": 0.7,
    "max_tokens": 1000,
    "timeout": 30,  # API超时时间（秒）
    # 优先从环境变量读取
    "api_key": os.getenv("API_KEY", ""),
    "api_base": os.getenv("API_BASE", ""),
    "org_id": "",
    "project_id": ""
}
