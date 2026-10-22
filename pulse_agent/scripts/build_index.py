from pulse_agent.knowledge.retrieve import Knowledge
from pulse_agent.runtime.settings import ROOT

if __name__ == "__main__":
    directory = ROOT / "runtime/data"
    directory.mkdir(exist_ok=True)
    index = Knowledge(directory / "knowledge.sqlite")
    print(f"FTS5 index ready; startup {index.cold_start_ms:.2f} ms; {len(index.rendered)} chunks")
    index.close()
