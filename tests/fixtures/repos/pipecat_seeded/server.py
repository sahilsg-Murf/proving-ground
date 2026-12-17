from fastapi import FastAPI, WebSocket

app = FastAPI()


@app.websocket("/ws")
async def ws(websocket: WebSocket):
    from bot import run_bot

    await websocket.accept()
    start = await websocket.receive_json()
    await run_bot(websocket, start["streamSid"], start["callSid"])
