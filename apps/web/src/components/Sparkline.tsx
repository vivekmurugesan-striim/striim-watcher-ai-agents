/** A minimal inline-SVG line chart: no axes, just shape, with an optional
 * dashed threshold line. Null points break the line rather than drawing to 0. */
export default function Sparkline({
  values,
  threshold,
  height = 48,
  className = "text-accent",
  label,
}: {
  values: (number | null)[];
  threshold?: number;
  height?: number;
  className?: string;
  label: string;
}) {
  const numeric = values.filter((v): v is number => v !== null);
  if (numeric.length < 2) {
    return <p className="text-xs text-slate-400">Not enough data points yet.</p>;
  }
  const width = 300;
  const max = Math.max(...numeric, threshold ?? -Infinity);
  const min = Math.min(...numeric, 0);
  const span = max - min || 1;
  const x = (i: number) => (i / (values.length - 1)) * width;
  const y = (v: number) => height - 2 - ((v - min) / span) * (height - 4);

  const segments: string[] = [];
  let current = "";
  values.forEach((v, i) => {
    if (v === null) {
      if (current) segments.push(current);
      current = "";
      return;
    }
    current += `${current ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
  });
  if (current) segments.push(current);

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      className={`h-12 w-full ${className}`}
      role="img"
      aria-label={label}
    >
      {threshold !== undefined && (
        <line
          x1={0}
          x2={width}
          y1={y(threshold)}
          y2={y(threshold)}
          className="stroke-warn"
          strokeDasharray="4 4"
          strokeWidth={1}
          vectorEffect="non-scaling-stroke"
        />
      )}
      {segments.map((d, i) => (
        <path
          key={i}
          d={d}
          fill="none"
          stroke="currentColor"
          strokeWidth={1.75}
          vectorEffect="non-scaling-stroke"
        />
      ))}
    </svg>
  );
}
