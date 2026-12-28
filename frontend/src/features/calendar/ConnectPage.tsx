// The first thing on an empty Calendar (A239): without a connected page there is nothing to show, so say how to get
// the posts here. Gone as soon as one account is picked.
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import { api } from "../../api/client";
import type { ChannelAccount } from "../../api/types";
import { keys } from "../../app/query";
import { useSession } from "../../app/session";
import { linkButtonClass } from "../posts/shared";

export function ConnectPage({ brandId }: { brandId: string }) {
  const { can } = useSession();
  const accounts = useQuery({
    queryKey: keys.channelAccounts(brandId),
    queryFn: () => api.get<ChannelAccount[]>(`/brands/${encodeURIComponent(brandId)}/channel-accounts`),
    enabled: brandId !== "",
  });
  if (!accounts.data || accounts.data.some((account) => account.account_id)) return null;
  return (
    <section data-testid="calendar-connect" className="flex min-w-0 flex-wrap items-center justify-between gap-3 rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-3">
      <div className="min-w-0 flex-1 basis-64">
        <p className="text-base font-semibold text-slate-900">Connect your LinkedIn page</p>
        <p className="text-sm text-slate-700">Then this calendar shows what already went out and what goes out next.</p>
      </div>
      {can("admin") ? (
        <Link to="/connections" className={linkButtonClass("primary")} data-testid="calendar-connect-link">
          Connect LinkedIn
        </Link>
      ) : (
        <p className="text-sm text-slate-700">An admin of your organisation connects it.</p>
      )}
    </section>
  );
}
