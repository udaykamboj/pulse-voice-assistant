import uvicorn
if __name__ == "__main__":
    uvicorn.run("pulse_agent.service.api:create_app", factory=True, host="127.0.0.1", port=7862, access_log=False)
