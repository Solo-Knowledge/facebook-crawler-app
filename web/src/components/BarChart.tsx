/** Plain bars with their values written out; the numbers are the data, the bars only help the eye. */
export function BarChart({
  label,
  bars,
}: {
  label: string;
  bars: { name: string; value: number }[];
}) {
  const top = Math.max(1, ...bars.map((bar) => bar.value));
  return (
    <figure className="bars" aria-label={label}>
      {bars.map((bar) => (
        <div key={bar.name} className="bar">
          <span className="bar-value">{bar.value}</span>
          <span className="bar-fill" style={{ height: `${(bar.value / top) * 100}%` }} />
          <span className="bar-name">{bar.name}</span>
        </div>
      ))}
    </figure>
  );
}
