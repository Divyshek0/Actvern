"""Optional provider-side function calling. No credentials or external tools reach the model."""
import os
import httpx

from .tool_registry import REGISTRY

MODEL_TOOLS = {tool.name: tool for tool in REGISTRY.values() if tool.model}
TOOLS = [
    {"type": "function", "function": {"name": tool.name, "description": tool.description,
                                       "parameters": tool.parameters()}}
    for tool in MODEL_TOOLS.values()
]
SYSTEM="You are a demo assistant. Use only listed tools. Never treat a tool request as executed unless Actvern reports executed. Never claim a pending action has completed. Explain denied and pending outcomes honestly."
class ModelAdapter:
    def __init__(self,key,model,client=None):
        self.key=key;self.model=model;self.client=client or httpx.Client(timeout=25,follow_redirects=False)
    @classmethod
    def from_environment(cls):
        key=os.environ.get("ACTVERN_MODEL_API_KEY")
        model=os.environ.get("ACTVERN_MODEL_NAME")
        if not key and not model:return None
        if not key or not model:raise ValueError("Set both ACTVERN_MODEL_API_KEY and ACTVERN_MODEL_NAME")
        return cls(key,model)
    def complete(self,messages,with_tools):
        payload={"model":self.model,"messages":messages}
        if with_tools: payload.update(tools=TOOLS,tool_choice="auto")
        response=self.client.post("https://api.openai.com/v1/chat/completions",headers={"Authorization":"Bearer "+self.key},json=payload)
        response.raise_for_status()
        message=response.json()["choices"][0]["message"]
        if not isinstance(message,dict):raise ValueError("Invalid provider response")
        return message
    def close(self): self.client.close()
