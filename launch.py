import asyncio
import webbrowser

import uvicorn
from main import app


class StudioServer(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if self.started:
            url = f"http://{self.config.host}:{self.config.port}"
            asyncio.get_running_loop().run_in_executor(None, webbrowser.open, url)


if __name__ == "__main__":
    StudioServer(uvicorn.Config(app, host="127.0.0.1", port=8765)).run()
