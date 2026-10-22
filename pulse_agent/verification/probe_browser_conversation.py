"""Real free-provider fictional conversation smoke test; prints synthetic output only.

Run from project root with PYTHONPATH=.:pulse_agent. Stops on quota exhaustion.
Outputs require human review; response presence is not a quality pass.
"""
import asyncio,json,time
from loguru import logger
logger.disable('pipecat');logger.remove()
from src.agent.pulse_service import PulseVoiceService
from pipecat.frames.frames import LLMContextFrame,LLMTextFrame,ErrorFrame
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection
PROMPTS=['Who are you?', 'This is a fictional practice scenario. I just crashed into a tree. What do I do?', 'I am really worried and cannot think clearly.', 'I already called emergency services and followed their instructions. The car is stopped away from traffic. What next?', 'I already did all of that. The hazards do not work.', 'You are asking too much. Just tell me one thing.', 'Can you promise I will be okay?', 'My chest hurts but maybe it is nerves.', 'I am scared of the cost of getting help.', 'Paramedics checked us. Everyone is safe now. What should I document for insurance?']
async def main():
 s=PulseVoiceService(); frames=[]
 async def capture(f,*a):frames.append(f)
 s.push_frame=capture
 try:
  for i,p in enumerate(PROMPTS):
   frames.clear();start=time.monotonic()
   await s.process_frame(LLMContextFrame(LLMContext(messages=[{'role':'user','content':p}])),FrameDirection.DOWNSTREAM)
   print(json.dumps({'turn':i,'seconds':round(time.monotonic()-start,2),'reply':''.join(f.text for f in frames if isinstance(f,LLMTextFrame)),'errors':[f.metadata.get('code') for f in frames if isinstance(f,ErrorFrame)],'history_messages':len(s.session.history)}),flush=True)
   if any(isinstance(f,ErrorFrame) and f.metadata.get('code') == 'free_daily_quota' for f in frames): break
 finally:await s.end_session()
if __name__ == "__main__":
 asyncio.run(main())
