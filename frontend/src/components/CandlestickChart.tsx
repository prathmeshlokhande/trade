import { useEffect, useRef } from "react";
import { createChart, ColorType, type UTCTimestamp } from "lightweight-charts";
import type { CandleOverlays, CandlePoint } from "../types/api";

export function CandlestickChart({
  data,
  overlays,
  showEma = true,
  showVwap = true,
  showBb = false,
  height = 380,
}: {
  data: CandlePoint[];
  overlays?: CandleOverlays;
  showEma?: boolean;
  showVwap?: boolean;
  showBb?: boolean;
  height?: number;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!containerRef.current) return;

    const chart = createChart(containerRef.current, {
      height,
      width: containerRef.current.clientWidth,
      layout: {
        background: { type: ColorType.Solid, color: "#0f1623" },
        textColor: "#94a3b8",
      },
      grid: {
        vertLines: { color: "#1e293b" },
        horzLines: { color: "#1e293b" },
      },
      crosshair: {
        vertLine: { color: "#38bdf8" },
        horzLine: { color: "#38bdf8" },
      },
      rightPriceScale: {
        borderColor: "#22304a",
      },
      timeScale: {
        borderColor: "#22304a",
        timeVisible: true,
        secondsVisible: false,
      },
    });

    const candleSeries = chart.addCandlestickSeries({
      upColor: "#10b981",
      downColor: "#f43f5e",
      borderVisible: false,
      wickUpColor: "#10b981",
      wickDownColor: "#f43f5e",
    });

    candleSeries.setData(
      data.map((d) => ({
        time: d.time as UTCTimestamp,
        open: d.open,
        high: d.high,
        low: d.low,
        close: d.close,
      })),
    );

    if (overlays && showEma) {
      const ema9 = chart.addLineSeries({ color: "#38bdf8", lineWidth: 1, title: "EMA9" });
      ema9.setData(overlays.ema9.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
      const ema21 = chart.addLineSeries({ color: "#f59e0b", lineWidth: 1, title: "EMA21" });
      ema21.setData(overlays.ema21.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
    }
    if (overlays && showVwap) {
      const vwap = chart.addLineSeries({ color: "#a78bfa", lineWidth: 2, title: "VWAP" });
      vwap.setData(overlays.vwap.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
    }
    if (overlays && showBb) {
      const bbU = chart.addLineSeries({ color: "#64748b", lineWidth: 1, lineStyle: 2, title: "BB+" });
      bbU.setData(overlays.bb_upper.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
      const bbL = chart.addLineSeries({ color: "#64748b", lineWidth: 1, lineStyle: 2, title: "BB-" });
      bbL.setData(overlays.bb_lower.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
    }

    chart.timeScale().fitContent();

    const onResize = () => {
      if (containerRef.current) {
        chart.applyOptions({ width: containerRef.current.clientWidth });
      }
    };
    window.addEventListener("resize", onResize);

    return () => {
      window.removeEventListener("resize", onResize);
      chart.remove();
    };
  }, [data, overlays, showEma, showVwap, showBb, height]);

  return <div ref={containerRef} className="w-full overflow-hidden rounded-lg border border-terminal-border" />;
}
