import { useEffect, useRef, useState } from "react";
import {
  Room,
  RoomEvent,
  Track,
  type RemoteTrack,
  type RemoteTrackPublication,
  type RemoteParticipant,
} from "livekit-client";

export type VoiceStatus =
  | "idle"
  | "connecting"
  | "active"
  | "agent-speaking"
  | "error";

export interface VoiceRoomState {
  status: VoiceStatus;
  error: string | null;
}

interface TokenResponse {
  url: string;
  token: string;
  room: string;
  identity: string;
  error?: string;
}

/**
 * Joins a LiveKit room for the current chat session and publishes the user's
 * microphone. The agent worker (a separate Python process) joins the same
 * room and handles STT → Chat.send → TTS. The visual chat UI keeps rendering
 * tool calls / sub-agent events / browser frames over the existing /ws/chat —
 * this hook only owns the audio channel.
 */
export function useVoiceRoom(
  sessionId: string | null,
  enabled: boolean,
): VoiceRoomState {
  const [state, setState] = useState<VoiceRoomState>({
    status: "idle",
    error: null,
  });
  const roomRef = useRef<Room | null>(null);

  useEffect(() => {
    if (!enabled || !sessionId) {
      // Tear down any existing room if the user toggled voice off or switched session.
      const r = roomRef.current;
      if (r) {
        roomRef.current = null;
        r.disconnect().catch(() => {});
      }
      setState({ status: "idle", error: null });
      return;
    }

    let cancelled = false;
    setState({ status: "connecting", error: null });

    (async () => {
      try {
        const tokenResp = await fetch("/voice/token", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ session_id: sessionId }),
        });
        if (!tokenResp.ok) {
          throw new Error(`token endpoint returned ${tokenResp.status}`);
        }
        const data: TokenResponse = await tokenResp.json();
        if (data.error) throw new Error(data.error);
        if (cancelled) return;

        const room = new Room({
          adaptiveStream: true,
          dynacast: true,
        });
        roomRef.current = room;

        room.on(RoomEvent.TrackSubscribed, (
          track: RemoteTrack,
          _pub: RemoteTrackPublication,
          _participant: RemoteParticipant,
        ) => {
          if (track.kind === Track.Kind.Audio) {
            const el = track.attach();
            el.style.display = "none";
            document.body.appendChild(el);
          }
        });

        room.on(RoomEvent.TrackUnsubscribed, (track: RemoteTrack) => {
          track.detach().forEach((el) => el.remove());
        });

        room.on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
          const remoteSpeaking = speakers.some(
            (p) => p.identity !== room.localParticipant.identity,
          );
          setState((prev) => ({
            ...prev,
            status: remoteSpeaking ? "agent-speaking" : "active",
          }));
        });

        room.on(RoomEvent.Disconnected, () => {
          if (!cancelled) {
            setState({ status: "idle", error: null });
          }
        });

        await room.connect(data.url, data.token);
        await room.localParticipant.setMicrophoneEnabled(true);

        if (cancelled) {
          await room.disconnect();
          return;
        }
        setState({ status: "active", error: null });
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        if (!cancelled) {
          setState({ status: "error", error: msg });
        }
      }
    })();

    return () => {
      cancelled = true;
      const r = roomRef.current;
      if (r) {
        roomRef.current = null;
        r.disconnect().catch(() => {});
      }
    };
  }, [enabled, sessionId]);

  return state;
}
