import type { ScoreBreakdownItem } from "../api/reportTypes";

export function RiskBreakdownTable({
  items,
}: {
  items: ScoreBreakdownItem[];
}) {
  return (
    <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4 shadow-xs">
      <h2 className="text-sm font-semibold text-slate-900">Risk Indicator Breakdown</h2>
      {items.length === 0 ? (
        <p className="mt-2 text-xs text-slate-500">
          No recognized risk indicators triggered. This does not guarantee the opportunity is safe.
        </p>
      ) : (
        <div className="mt-3 max-w-full overflow-x-auto">
          <table className="w-full min-w-[420px] text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="pb-2 pr-3 font-medium">Indicator</th>
                <th className="pb-2 pr-3 font-medium">Severity</th>
                <th className="pb-2 pr-3 text-right font-medium">Weight</th>
                <th className="pb-2 font-medium">Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {items.map((item, i) => (
                <tr key={`${item.code}-${i}`} className="align-top">
                  <td className="py-2 pr-3 font-mono text-[11px] text-slate-800">
                    {item.code}
                  </td>
                  <td className="py-2 pr-3 capitalize text-slate-700">
                    {item.severity}
                  </td>
                  <td className="py-2 pr-3 text-right font-mono tabular-nums text-slate-900">
                    +{item.weight}
                  </td>
                  <td className="py-2 text-slate-600">{item.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
