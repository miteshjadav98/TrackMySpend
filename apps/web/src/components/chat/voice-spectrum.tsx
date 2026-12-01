import { useEffect, useRef } from "react";

const BAR_COUNT = 20;
const BAR_INDEXES = Array.from({ length: BAR_COUNT }, (_, index) => index);

export function VoiceSpectrum({ analyser }: { analyser: AnalyserNode }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const bars = ref.current?.querySelectorAll("span") ?? [];
    const frequencies = new Uint8Array(analyser.frequencyBinCount);
    const binWidth = analyser.context.sampleRate / analyser.fftSize;
    // Space the bands logarithmically so lower voice frequencies have room to show.
    const edges = Array.from({ length: BAR_COUNT + 1 }, (_, index) =>
      Math.floor(100 * 64 ** (index / BAR_COUNT) / binWidth),
    );
    let frame = 0;

    function draw() {
      analyser.getByteFrequencyData(frequencies);
      bars.forEach((bar, index) => {
        let peak = 0;
        const end = Math.min(frequencies.length, Math.max(edges[index] + 1, edges[index + 1]));
        for (let bin = edges[index]; bin < end; bin++) {
          peak = Math.max(peak, frequencies[bin]);
        }
        bar.style.transform = `scaleY(${0.08 + 0.92 * peak / 255})`;
      });
      frame = window.requestAnimationFrame(draw);
    }

    draw();
    return () => window.cancelAnimationFrame(frame);
  }, [analyser]);

  return (
    <div
      ref={ref}
      aria-hidden="true"
      data-testid="voice-spectrum"
      className="flex h-8 w-full items-center justify-center gap-1.5 rounded-lg bg-sky-wash"
    >
      {BAR_INDEXES.map(index => (
        <span key={index} className="h-5 w-1 rounded-full bg-sky-deep" style={{ transform: "scaleY(0.08)" }} />
      ))}
    </div>
  );
}
