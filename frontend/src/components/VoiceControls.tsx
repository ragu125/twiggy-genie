import React, { useEffect, useRef, useState } from 'react';
import { Mic, MicOff, Volume2, VolumeX, X } from 'lucide-react';

export type GenieLanguage = 'auto' | 'en' | 'ta' | 'tanglish' | 'hi' | 'hinglish';

const LANG_TO_BCP47: Record<GenieLanguage, string> = {
  auto: 'en-IN',
  en: 'en-IN',
  ta: 'ta-IN',
  tanglish: 'en-IN',
  hi: 'hi-IN',
  hinglish: 'en-IN',
};

type SpeechRecognitionLike = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  start: () => void;
  stop: () => void;
  abort: () => void;
  onresult: ((ev: { results: ArrayLike<{ 0: { transcript: string } }> }) => void) | null;
  onerror: ((ev: { error: string }) => void) | null;
  onend: (() => void) | null;
};

function getSpeechRecognitionCtor(): (new () => SpeechRecognitionLike) | null {
  if (typeof window === 'undefined') return null;
  const w = window as unknown as {
    SpeechRecognition?: new () => SpeechRecognitionLike;
    webkitSpeechRecognition?: new () => SpeechRecognitionLike;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function isSpeechRecognitionSupported(): boolean {
  return getSpeechRecognitionCtor() !== null;
}

export function isSpeechSynthesisSupported(): boolean {
  return typeof window !== 'undefined' && 'speechSynthesis' in window;
}

export function speakText(text: string, lang: GenieLanguage, muted: boolean): void {
  if (muted || !isSpeechSynthesisSupported() || !text.trim()) return;
  window.speechSynthesis.cancel();
  const utter = new SpeechSynthesisUtterance(text);
  utter.lang = LANG_TO_BCP47[lang] ?? 'en-IN';
  utter.rate = 1.0;
  window.speechSynthesis.speak(utter);
}

export function stopSpeaking(): void {
  if (isSpeechSynthesisSupported()) {
    window.speechSynthesis.cancel();
  }
}

interface VoiceMicButtonProps {
  language: GenieLanguage;
  disabled?: boolean;
  onTranscript: (text: string) => void;
  onStatusChange?: (status: { listening: boolean; error: string | null }) => void;
}

export const VoiceMicButton: React.FC<VoiceMicButtonProps> = ({
  language,
  disabled,
  onTranscript,
  onStatusChange,
}) => {
  const [listening, setListening] = useState(false);
  const [supported] = useState<boolean>(() => isSpeechRecognitionSupported());
  const recRef = useRef<SpeechRecognitionLike | null>(null);

  useEffect(() => {
    return () => {
      recRef.current?.abort();
      recRef.current = null;
    };
  }, []);

  const notify = (isListening: boolean, error: string | null) => {
    setListening(isListening);
    onStatusChange?.({ listening: isListening, error });
  };

  const handleToggle = () => {
    if (!supported) {
      notify(
        false,
        'Voice input is not supported in this browser. Please type your message instead.',
      );
      return;
    }
    if (listening && recRef.current) {
      recRef.current.stop();
      notify(false, null);
      return;
    }

    const Ctor = getSpeechRecognitionCtor();
    if (!Ctor) return;
    const rec = new Ctor();
    rec.lang = LANG_TO_BCP47[language] ?? 'en-IN';
    rec.interimResults = true;
    rec.continuous = false;
    rec.maxAlternatives = 1;

    rec.onresult = (ev) => {
      let combined = '';
      for (let i = 0; i < ev.results.length; i += 1) {
        combined += ev.results[i][0].transcript;
      }
      if (combined.trim()) {
        onTranscript(combined.trim());
      }
    };
    rec.onerror = (ev) => {
      const code = ev.error;
      const msg =
        code === 'not-allowed' || code === 'service-not-allowed'
          ? 'Microphone permission was denied. Enable mic access in browser settings or type instead.'
          : code === 'no-speech'
            ? 'No speech detected. Try again or type your message.'
            : `Voice recognition error (${code}). Please type instead.`;
      notify(false, msg);
    };
    rec.onend = () => {
      recRef.current = null;
      notify(false, null);
    };

    try {
      recRef.current = rec;
      notify(true, null);
      rec.start();
    } catch {
      recRef.current = null;
      notify(false, 'Unable to start microphone. Please type your message instead.');
    }
  };

  const handleCancel = () => {
    recRef.current?.abort();
    recRef.current = null;
    notify(false, null);
  };

  return (
    <div className="flex items-center gap-1">
      <button
        type="button"
        disabled={disabled}
        onClick={handleToggle}
        data-testid="voice-mic-button"
        className={`inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border transition disabled:opacity-50 ${
          listening
            ? 'border-rose-500 bg-rose-500 text-white motion-safe:animate-pulse'
            : supported
              ? 'border-zinc-300 bg-white text-zinc-700 hover:border-brand-400 hover:text-brand-600 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200'
              : 'border-zinc-200 bg-zinc-100 text-zinc-400 dark:border-zinc-800 dark:bg-zinc-900/50'
        }`}
        aria-label={listening ? 'Stop voice recording' : 'Start voice input'}
        title={
          supported
            ? listening
              ? 'Stop recording'
              : `Speak (${LANG_TO_BCP47[language]}) — transcript stays editable before send`
            : 'Voice input unavailable in this browser'
        }
      >
        {listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
      </button>
      {listening && (
        <button
          type="button"
          onClick={handleCancel}
          className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-zinc-200 text-zinc-700 hover:bg-zinc-300 dark:bg-zinc-800 dark:text-zinc-200"
          aria-label="Cancel voice recording"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
};

export const TtsMuteButton: React.FC<{
  muted: boolean;
  onToggle: () => void;
}> = ({ muted, onToggle }) => (
  <button
    type="button"
    onClick={() => {
      if (!muted) stopSpeaking();
      onToggle();
    }}
    className="inline-flex items-center gap-1 rounded-xl border border-zinc-200 bg-white px-2.5 py-1.5 text-[11px] font-bold text-zinc-600 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300"
    aria-label={muted ? 'Enable voice responses' : 'Mute voice responses'}
    title={muted ? 'Unmute browser TTS' : 'Mute browser TTS'}
  >
    {muted ? <VolumeX className="h-3.5 w-3.5" /> : <Volume2 className="h-3.5 w-3.5 text-brand-500" />}
    <span className="hidden sm:inline">{muted ? 'Muted' : 'TTS On'}</span>
  </button>
);
