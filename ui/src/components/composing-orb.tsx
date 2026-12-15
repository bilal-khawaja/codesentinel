import { useEffect, useRef } from 'react';
import { MODE_FRAMES, paintFrame, resolvePreset } from 'thinking-orbs/engine';

/** The largest size the package is tuned for. */
const DESIGN = 64;

/**
 * The `composing` orb of thinking-orbs, at any size. Its component stops at 64px and stretching
 * that canvas blurs it, so the same frames are drawn here on a larger one.
 */
export function ComposingOrb({ size, dark }: { size: number; dark: boolean }) {
    const ref = useRef<HTMLCanvasElement>(null);

    useEffect(() => {
        const canvas = ref.current;
        const context = canvas?.getContext('2d');
        if (!canvas || !context) return;

        const ratio = window.devicePixelRatio || 1;
        canvas.width = size * ratio;
        canvas.height = size * ratio;
        const zoom = (size / DESIGN) * ratio;
        context.setTransform(zoom, 0, 0, zoom, 0, 0);

        const { mode, speed, opts } = resolvePreset('composing', DESIGN);
        const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        let frame = 0;

        const draw = (ms: number) => {
            context.clearRect(0, 0, DESIGN, DESIGN);
            paintFrame(context, MODE_FRAMES[mode](DESIGN, (ms / 1000) * speed, opts), dark);
            if (!still) frame = requestAnimationFrame(draw);
        };

        frame = requestAnimationFrame(draw);
        return () => cancelAnimationFrame(frame);
    }, [size, dark]);

    return <canvas ref={ref} aria-hidden="true" className="shrink-0" style={{ width: size, height: size }} />;
}
