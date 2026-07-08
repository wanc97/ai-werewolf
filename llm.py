"""
LLM API调用模块
支持OpenAI兼容API
"""

import os
from typing import Optional


class LLMClient:
    """LLM客户端基类"""
    
    def __init__(self, config: dict):
        self.config = config
        self.model_name = config.get("model_name", "gpt-4")
        self.temperature = config.get("temperature", 0.7)
        self.max_tokens = config.get("max_tokens", 1000)
    
    def call(self, system_prompt: str, user_prompt: str) -> str:
        raise NotImplementedError
    
    def call_with_history(self, system_prompt: str, user_prompt: str, 
                         conversation_history: list = None) -> str:
        raise NotImplementedError


class OpenAILLMClient(LLMClient):
    """OpenAI兼容API客户端"""
    
    def __init__(self, config: dict):
        super().__init__(config)
        self.api_key = config.get("api_key", os.getenv("API_KEY", os.getenv("OPENAI_API_KEY", "")))
        self.api_base = config.get("api_base", os.getenv("OPENAI_API_BASE", "https://api.openai.com/v1"))
        self.org_id = config.get("org_id", os.getenv("OPENAI_ORG_ID", ""))
        self.project_id = config.get("project_id", os.getenv("OPENAI_PROJECT_ID", ""))
        self.timeout = config.get("timeout", 30)  # 默认30秒超时
        
        # 使用OpenAI客户端实例而非模块级配置
        from openai import OpenAI
        
        client_kwargs = {
            "api_key": self.api_key,
            "timeout": self.timeout
        }
        if self.api_base:
            client_kwargs["base_url"] = self.api_base
        if self.org_id:
            client_kwargs["organization"] = self.org_id
        if self.project_id:
            client_kwargs["project"] = self.project_id
        
        self.client = OpenAI(**client_kwargs)
    
    def call(self, system_prompt: str, user_prompt: str) -> str:
        return self.call_with_history(system_prompt, user_prompt, None)
    
    def call_with_history(self, system_prompt: str, user_prompt: str, 
                         conversation_history: list = None) -> str:
        try:
            messages = [{"role": "system", "content": system_prompt}]
            if conversation_history:
                messages.extend(conversation_history)
            if user_prompt:
                messages.append({"role": "user", "content": user_prompt})
            
            response = self.client.chat.completions.create(
                model=self.model_name,
                messages=messages,
                temperature=self.temperature,
                max_tokens=self.max_tokens
            )
            return response.choices[0].message.content.strip()
        except Exception as e:
            return f"[API错误: {str(e)}]"


def get_llm_client(config: dict) -> Optional[LLMClient]:
    """获取LLM客户端实例"""
    llm_type = config.get("llm_type", "openai").lower()
    
    if llm_type in ("openai", "compat"):
        return OpenAILLMClient(config)
    else:
        raise ValueError(f"不支持的LLM类型: {llm_type}")


def call_llm(system_prompt: str, user_prompt: str, config: dict) -> str:
    """便捷函数：直接调用LLM"""
    client = get_llm_client(config)
    if client is None:
        return "未配置LLM客户端"
    return client.call(system_prompt, user_prompt)
