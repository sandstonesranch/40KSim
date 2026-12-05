import uvicorn
from roster_creator.src.roster_creator.api import app

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")