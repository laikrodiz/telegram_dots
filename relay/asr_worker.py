"""Small offline subprocess entry point; this process never downloads a model."""
import sys
import wave
import numpy as np
from pathlib import Path
from faster_whisper import WhisperModel

if __name__=='__main__':
    model=Path(sys.argv[1])
    if not model.is_dir() or not (model/'model.bin').is_file():raise SystemExit(2)
    asr=WhisperModel(str(model),device='cpu',compute_type='int8',cpu_threads=2,num_workers=1,local_files_only=True)
    with wave.open(sys.argv[2],'rb') as w:
        if w.getnchannels()!=1 or w.getsampwidth()!=2 or w.getframerate()!=16000 or not 1<=w.getnframes()<=4_800_000:raise SystemExit(2)
        samples=np.frombuffer(w.readframes(w.getnframes()),dtype='<i2').astype(np.float32)/32768.0
    segments,_=asr.transcribe(samples,beam_size=5,temperature=0.0,vad_filter=True,vad_parameters={'min_silence_duration_ms':500},condition_on_previous_text=False)
    parts=[]
    size=0
    for part in segments:
        parts.append(part.text.strip());size+=len(part.text)
        if size>=6000:break
    print(' '.join(parts)[:6000])
