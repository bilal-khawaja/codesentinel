import { useCallback, useState, type ReactNode } from 'react';

/** The dock's height, so the messages can be padded to scroll clear of it. */
export function useDockHeight() {
    const [height, setHeight] = useState(0);
    const ref = useCallback((element: HTMLDivElement | null) => {
        if (!element) return;
        const observer = new ResizeObserver(() => setHeight(element.offsetHeight));
        observer.observe(element);
        return () => observer.disconnect();
    }, []);
    return [ref, height] as const;
}

/** Floats the prompt box over the bottom of a chat; messages scroll behind it, blurred. */
export function ChatDock({ ref, children }: { ref: React.Ref<HTMLDivElement>; children: ReactNode }) {
    return (
        // Stops short of the right edge so the scrollbar stays usable.
        <div ref={ref} className="pointer-events-none absolute right-2.5 bottom-0 left-0 flex justify-center px-4 pt-1 pb-3">
            <div className="absolute inset-x-0 bottom-0 top-1/2 bg-background/50 backdrop-blur-sm [mask-image:linear-gradient(to_bottom,transparent,black_30%)]" />
            <div className="pointer-events-auto relative mx-auto w-full min-w-[260px] max-w-[90%] sm:max-w-md lg:max-w-[39rem]">
                {children}
            </div>
        </div>
    );
}
