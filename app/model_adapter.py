"""Optional provider-side function calling. No credentials or external tools reach the model."""
import os
import httpx

TOOLS=[
 {"type":"function","function":{"name":"customer_read","description":"Read the synthetic customer in this workspace","parameters":{"type":"object","properties":{},"additionalProperties":False}}},
 {"type":"function","function":{"name":"customer_update","description":"Request a status update; requires human approval","parameters":{"type":"object","properties":{"next_status":{"type":"string","enum":["active","inactive"]}},"required":["next_status"],"additionalProperties":False}}},
 {"type":"function","function":{"name":"customer_delete","description":"Request deletion (policy always denies)","parameters":{"type":"object","properties":{},"additionalProperties":False}}},
 {"type":"function","function":{"name":"system_time","description":"Get current UTC time from Actvern","parameters":{"type":"object","properties":{},"additionalProperties":False}}},
 {"type":"function","function":{"name":"math_calculate","description":"Calculate basic arithmetic with two finite numbers","parameters":{"type":"object","properties":{"operation":{"type":"string","enum":["add","subtract","multiply","divide"]},"left":{"type":"number"},"right":{"type":"number"}},"required":["operation","left","right"],"additionalProperties":False}}},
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
