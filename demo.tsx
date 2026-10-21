"use client";

import React, { useState } from "react";
import { VoicePoweredOrb } from "@/components/ui/voice-powered-orb";
import { Button } from "@/components/ui/button";
import { Mic, MicOff } from "lucide-react";

export default function VoicePoweredOrbPage() {
  const [isRecording, setIsRecording] = useState(false);
  const [, setVoiceDetected] = useState(false);
  const [scale, setScale] = useState(0.79);

  return (
    <div className="min-h-screen bg-background flex items-center justify-center p-8">
      <div className="flex flex-col items-center space-y-8">
        {/* The frame stays fixed; `scale` changes the circle's radius inside it */}
        <div className="w-96 h-96 max-w-full relative">
          <VoicePoweredOrb
            enableVoiceControl={isRecording}
            scale={scale}
            className="rounded-xl overflow-hidden border border-border bg-card"
            onVoiceDetected={setVoiceDetected}
          />
        </div>

        <label className="flex w-80 max-w-full items-center gap-3 text-sm text-muted-foreground">
          Orb size
          <input
            type="range"
            min={40}
            max={120}
            value={Math.round(scale * 100)}
            onChange={(e) => setScale(Number(e.target.value) / 100)}
            className="flex-1 accent-foreground"
          />
          <span className="w-12 text-right tabular-nums text-foreground">
            {Math.round(scale * 100)}%
          </span>
        </label>

        <Button
          onClick={() => setIsRecording((r) => !r)}
          variant={isRecording ? "destructive" : "default"}
          size="lg"
          className="px-8 py-3"
        >
          {isRecording ? (
            <>
              <MicOff className="w-5 h-5 mr-3" />
              Stop recording
            </>
          ) : (
            <>
              <Mic className="w-5 h-5 mr-3" />
              Start recording
            </>
          )}
        </Button>

        <p className="text-muted-foreground text-center max-w-md">
          Click the button to enable voice control, then speak to see the orb respond.
        </p>
      </div>
    </div>
  );
}
