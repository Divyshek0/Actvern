"""End-to-end test of the actual MCP stdio subprocess, not a mocked protocol."""
import asyncio
import os
import socket
import threading
import sys
import tempfile
import time
import unittest
from pathlib import Path
import httpx
import uvicorn
from app.main import create_app
from app.file_demo import FileDemo
from scripts.file_demo import bootstrap

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
except ImportError:
    ClientSession=None

@unittest.skipIf(ClientSession is None, "Install requirements-mcp.txt to run actual stdio integration")
class MCPBridgeTests(unittest.TestCase):
    def test_stdio_client_goes_through_real_gateway(self):
        with tempfile.TemporaryDirectory() as tmp:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
            url=f"http://127.0.0.1:{port}"
            boot="test-stdio-bootstrap-credential-32"
            # Explicit graceful ASGI shutdown closes the SQLite pool before
            # Windows temp-directory deletion. The MCP client still launches the
            # real bridge subprocess and exercises an actual loopback server.
            db = str(Path(tmp)/"db.sqlite3")
            file_ws, reviewer, file_token = bootstrap(db,boot)
            files = FileDemo.provision(file_ws,tmp)
            app=create_app(db,boot,files=files,allowed_hosts=("127.0.0.1",))
            server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning"))
            thread=threading.Thread(target=server.run,daemon=True)
            thread.start()
            try:
                with httpx.Client(base_url=url,trust_env=False,timeout=5) as api:
                    for _ in range(100):
                        try:
                            if api.get("/health").status_code==200:break
                        except httpx.HTTPError:pass
                        time.sleep(.1)
                    else:self.fail("Actual gateway did not start")
                    ws=api.post("/api/workspaces",headers={"Authorization":"Bearer "+boot},json={"name":"MCP"}).json()
                    admin={"Authorization":"Bearer "+ws["admin_token"]}
                    agent=api.post("/api/agents",headers=admin,json={"name":"MCP client","grants":["customer.read","customer.update","customer.delete","math.calculate"]}).json()
                    params=StdioServerParameters(command=sys.executable,args=["-m","sdk.mcp_bridge"],
                        env={"ACTVERN_AGENT_TOKEN":agent["token"],"ACTVERN_LOCAL_URL":url},cwd=str(Path.cwd()))
                    async def exercise():
                        async with stdio_client(params) as (read,write):
                            async with ClientSession(read,write) as session:
                                await session.initialize()
                                names={t.name for t in (await session.list_tools()).tools}
                                self.assertEqual(names,{"action_status","customer_read","customer_update","math_calculate"})
                                allowed=await session.call_tool("customer_read",{"request_key":"mcp-read-0001"})
                                self.assertEqual(allowed.structuredContent["status"],"executed")
                                self.assertFalse(allowed.isError)
                                pending=await session.call_tool("customer_update",{"request_key":"mcp-update-001","next_status":"inactive"})
                                self.assertEqual(pending.structuredContent["status"],"pending")
                                req=pending.structuredContent["id"]
                                held=await session.call_tool("action_status",{"request_id":req})
                                self.assertEqual(held.structuredContent["status"],"pending")
                                await asyncio.to_thread(api.post,"/api/approvals/"+req,headers=admin,json={"approve":True})
                                done=await session.call_tool("action_status",{"request_id":req})
                                self.assertEqual(done.structuredContent["status"],"executed")
                                blocked=await session.call_tool("customer_delete",{})
                                self.assertTrue(blocked.isError)
                                runtime=(await asyncio.to_thread(api.get,"/api/runtime",headers=admin)).json()
                                await asyncio.to_thread(api.put,"/api/runtime",headers=admin,json={"expected_version":runtime["version"],"paused":True,"action_limit":120,"chat_limit":10})
                                self.assertEqual({t.name for t in (await session.list_tools()).tools},{"action_status"})
                                self.assertTrue((await session.call_tool("customer_read",{})).isError)
                                await asyncio.to_thread(api.post,"/api/agents/"+agent["id"]+"/revoke",headers=admin)
                                self.assertEqual((await session.list_tools()).tools,[])
                                self.assertTrue((await session.call_tool("action_status",{"request_id":req})).isError)
                    asyncio.run(asyncio.wait_for(exercise(),timeout=45))
                    params.env["ACTVERN_AGENT_TOKEN"] = file_token
                    async def file_exercise():
                        async with stdio_client(params) as (read,write):
                            async with ClientSession(read,write) as session:
                                await session.initialize()
                                names = {t.name for t in (await session.list_tools()).tools}
                                self.assertEqual(names,{"action_status","file_list","file_read","file_create"})
                                intent = {"name":"demo.txt","content":"Untrusted sample","request_key":"create-mcp-file"}
                                held = (await session.call_tool("file_create",intent)).structuredContent
                                self.assertEqual(held["status"],"pending")
                                self.assertEqual((await session.call_tool("file_list",{})).structuredContent["result"]["names"],[])
                                response = await asyncio.to_thread(api.post,"/api/approvals/"+held["id"],
                                                                  headers=reviewer,json={"approve":True})
                                self.assertEqual(response.json()["status"],"executed")
                                data = await session.call_tool("file_read",{"name":"demo.txt"})
                                self.assertEqual(data.structuredContent["result"],{"text":"Untrusted sample","untrusted":True})
                                self.assertTrue((await session.call_tool("file_read",{"name":"../demo.txt"})).isError)
                    asyncio.run(asyncio.wait_for(file_exercise(),timeout=45))
            finally:
                server.should_exit=True
                thread.join(timeout=10)
                self.assertFalse(thread.is_alive(),"ASGI server did not shut down")
