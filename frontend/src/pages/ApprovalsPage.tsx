import { useCallback, useEffect, useState } from 'react';
import { useApp } from '@/stitch/context/AppContext';
import { ApiError, decideApproval, fetchApprovals } from '@/stitch/services/api';
import { ApprovalItem } from '@/stitch/types';

export function ApprovalsPage() {
  const { user, openSignInDialog } = useApp();
  const [items, setItems] = useState<ApprovalItem[]>([]);
  const [statusFilter, setStatusFilter] = useState('all');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reasonMap, setReasonMap] = useState<Record<string, string>>({});

  const loadApprovals = useCallback(async () => {
    if (!user) {
      setItems([]);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const list = await fetchApprovals(statusFilter);
      setItems(list);
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    } finally {
      setLoading(false);
    }
  }, [user, statusFilter]);

  useEffect(() => {
    void loadApprovals();
  }, [loadApprovals]);

  if (!user) {
    return (
      <>
        <div className="flex flex-col gap-xs">
          <h1 className="font-title text-title-lg text-on-surface">Approval Gates</h1>
          <p className="font-body text-body-md text-on-surface-muted">
            Review and authorize sensitive operations before execution.
          </p>
        </div>
        <section className="border border-border rounded bg-surface p-lg flex flex-col items-start gap-md">
          <h2 className="font-title text-title-md text-on-surface">Sign in required</h2>
          <button
            type="button"
            onClick={() => openSignInDialog('signin')}
            className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover"
          >
            Sign in
          </button>
        </section>
      </>
    );
  }

  const handleDecision = async (id: string, decision: 'approve' | 'reject') => {
    setError(null);
    try {
      const updated = await decideApproval(id, decision, reasonMap[id]);
      setItems((prev) => prev.map((a) => (a.id === id ? updated : a)));
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    }
  };

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-md">
        <div className="flex flex-col gap-xs">
          <h1 className="font-title text-title-lg text-on-surface">Approval Gates</h1>
          <p className="font-body text-body-md text-on-surface-muted">
            Human accountability for production deployments, schema changes, and destructive actions.
          </p>
        </div>

        <div className="flex items-center gap-xs">
          {['all', 'pending', 'approved', 'rejected'].map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`h-8 px-sm rounded border font-label text-label-sm capitalize ${
                statusFilter === st
                  ? 'bg-accent-soft text-accent-text border-border'
                  : 'bg-surface text-on-surface-muted border-border hover:bg-surface-elevated'
              }`}
            >
              {st}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="p-sm rounded bg-canvas border border-border flex items-start gap-sm" role="alert">
          <span className="w-2 h-2 rounded-full bg-status-error mt-1.5 shrink-0" aria-hidden="true" />
          <p className="font-body text-body-sm text-on-surface">{error}</p>
        </div>
      )}

      <section className="border border-border rounded bg-surface overflow-x-auto">
        <table className="w-full text-left border-collapse min-w-[700px]">
          <thead>
            <tr className="h-10 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
              <th className="px-md font-medium">Action</th>
              <th className="px-md font-medium">Project</th>
              <th className="px-md font-medium">Requested By</th>
              <th className="px-md font-medium">Status</th>
              <th className="px-md font-medium text-right">Decision</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border font-body text-body-sm">
            {loading ? (
              <tr>
                <td colSpan={5} className="px-md py-lg text-center text-on-surface-muted">
                  Loading approvals...
                </td>
              </tr>
            ) : items.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-md py-lg text-center text-on-surface-muted">
                  No approval requests found.
                </td>
              </tr>
            ) : (
              items.map((item) => (
                <tr key={item.id} className="h-12">
                  <td className="px-md font-label text-label-sm text-on-surface">
                    {item.actionType}
                  </td>
                  <td className="px-md font-mono text-mono-sm text-on-surface-muted">
                    {item.projectId}
                  </td>
                  <td className="px-md text-on-surface-muted">{item.requestedBy}</td>
                  <td className="px-md">
                    <span className="px-xs py-0.5 rounded-sm bg-accent-soft text-accent-text font-label text-label-sm">
                      {item.status}
                    </span>
                  </td>
                  <td className="px-md text-right whitespace-nowrap">
                    {item.status === 'pending' ? (
                      <div className="inline-flex items-center gap-xs">
                        <input
                          type="text"
                          placeholder="Reason (optional)"
                          value={reasonMap[item.id] ?? ''}
                          onChange={(e) =>
                            setReasonMap((prev) => ({ ...prev, [item.id]: e.target.value }))
                          }
                          className="h-7 w-36 px-xs rounded border border-border bg-surface text-xs"
                        />
                        <button
                          type="button"
                          onClick={() => void handleDecision(item.id, 'approve')}
                          className="h-7 px-sm rounded bg-accent text-on-accent text-xs hover:bg-accent-hover"
                        >
                          Approve
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDecision(item.id, 'reject')}
                          className="h-7 px-sm rounded border border-border-strong bg-surface text-status-error-text text-xs hover:bg-surface-elevated"
                        >
                          Reject
                        </button>
                      </div>
                    ) : (
                      <span className="text-on-surface-muted text-xs">
                        {item.approvedBy ? `By ${item.approvedBy}` : 'Decided'}
                      </span>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>
    </>
  );
}
