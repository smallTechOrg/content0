// The library: every post of this tenant as cards, with filters and "Load more".
import { useInfiniteQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { api } from "../../api/client";
import type { Channel, Format, PostList, PostStatus, PostSummary } from "../../api/types";
import { keys } from "../../app/query";
import { useBrands, useMaking, useSession } from "../../app/session";
import { Badge, Button, EmptyState, ErrorNote, Select, Spinner, TextInput } from "../../ui";
import { DueToday } from "../publish/DueToday";
import { ALL_CHANNELS, ALL_FORMATS, ALL_STATUSES, channelName, CheckChip, formatName, formatWhen, linkButtonClass, Loading, StatusBadge, statusName } from "../posts/shared";

const PAGE = 20;
const WORKING_POLL_MS = 3000;

function oneOf<T extends string>(value: string | null, allowed: readonly T[]): T | "" {
  return allowed.includes(value as T) ? (value as T) : "";
}

function PostCard({ post }: { post: PostSummary }) {
  return (
    <li className="min-w-0">
      <Link
        to={`/posts/${post.id}`}
        data-testid="post-card"
        data-post-id={post.id}
        data-status={post.status}
        className="flex h-full min-w-0 flex-col overflow-hidden rounded-lg border border-slate-200 bg-white hover:border-indigo-400 focus-visible:outline-2 focus-visible:outline-indigo-600"
      >
        <div className="flex aspect-[4/3] items-center justify-center overflow-hidden bg-slate-100">
          {post.thumbnail ? (
            <img src={post.thumbnail.url} alt="" loading="lazy" data-testid="post-card-thumbnail" className="h-full w-full object-contain" />
          ) : (
            <span className="px-3 text-center text-xs text-slate-500">{post.working ? "The agent is working on it" : "No visual yet"}</span>
          )}
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-2 p-3">
          <h2 className="line-clamp-2 break-words text-sm font-semibold text-slate-900" data-testid="post-card-title">
            {post.title}
          </h2>
          <p className="truncate text-xs text-slate-600">
            {post.brand_name} · {formatName(post.format)} · {post.channels.map(channelName).join(", ")}
          </p>
          <div className="mt-auto flex flex-wrap items-center gap-1.5">
            <StatusBadge status={post.status} testId="post-card-status" />
            {post.uploaded ? (
              <Badge tone="neutral" data-testid="card-uploaded">
                Uploaded
              </Badge>
            ) : null}
            {post.preflight ? <CheckChip summary={post.preflight} testId="post-card-checks" /> : null}
            {post.flags_count > 0 ? (
              <Badge tone="warning" data-testid="post-card-flags">
                {post.flags_count === 1 ? "1 flag" : `${post.flags_count} flags`}
              </Badge>
            ) : null}
            {post.working ? (
              <Badge tone="info" data-testid="post-card-working">
                <Spinner className="mr-1 h-3 w-3" /> Working
              </Badge>
            ) : null}
          </div>
          <p className="text-xs text-slate-500">Updated {formatWhen(post.updated_at)}</p>
        </div>
      </Link>
    </li>
  );
}

export default function LibraryPage() {
  const { can } = useSession();
  const making = useMaking();
  const { brands } = useBrands();
  const [params, setParams] = useSearchParams();
  const brandId = params.get("brand") ?? "";
  const status = oneOf<PostStatus>(params.get("status"), ALL_STATUSES);
  const channel = oneOf<Channel>(params.get("channel"), ALL_CHANNELS);
  const format = oneOf<Format>(params.get("format"), ALL_FORMATS);
  const q = params.get("q") ?? "";
  const [search, setSearch] = useState(q);

  const setFilter = (key: string, value: string) => {
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true },
    );
  };

  // the search box filters a moment after the person stops typing
  useEffect(() => {
    const text = search.trim();
    if (text === q) return;
    const timer = window.setTimeout(() => setFilter("q", text), 300);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search, q]);

  const filters = { brand_id: brandId, status, channel, format, q };
  const filtered = Boolean(brandId || status || channel || format || q);
  const query = useInfiniteQuery({
    queryKey: keys.posts(filters),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => api.get<PostList>("/posts", { ...filters, limit: PAGE, offset: pageParam }),
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((sum, page) => sum + page.items.length, 0);
      return last.items.length > 0 && loaded < last.total ? loaded : undefined;
    },
    refetchInterval: (current) => (current.state.data?.pages.some((page) => page.items.some((post) => post.working)) ? WORKING_POLL_MS : false),
  });
  const posts = query.data?.pages.flatMap((page) => page.items) ?? [];
  const total = query.data?.pages[0]?.total ?? 0;
  const clear = () => {
    setSearch("");
    setParams({}, { replace: true });
  };

  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Library</h1>
          {query.data ? (
            <p className="text-sm text-slate-600" data-testid="library-total">
              {total === 1 ? "1 post" : `${total} posts`}
            </p>
          ) : null}
        </div>
        {can("editor") ? (
          <div className="flex flex-wrap gap-2">
            {making ? (
              <Link to="/create" className={linkButtonClass()} data-testid="library-new">
                New post
              </Link>
            ) : null}
            <Link to="/add" className={linkButtonClass("primary")} data-testid="library-add">
              Add posts
            </Link>
          </div>
        ) : null}
      </div>

      <div className="mt-4 min-w-0 empty:hidden">
        <DueToday hideWhenEmpty />
      </div>

      <div className="mt-4 grid min-w-0 grid-cols-2 gap-2 md:grid-cols-5" data-testid="library-filters">
        <TextInput
          type="search"
          aria-label="Search posts"
          placeholder="Search title, topic, captions"
          data-testid="library-search"
          className="col-span-2 md:col-span-1"
          value={search}
          maxLength={200}
          onChange={(event) => setSearch(event.target.value)}
        />
        <Select aria-label="Brand" data-testid="filter-brand" value={brandId} onChange={(event) => setFilter("brand", event.target.value)}>
          <option value="">All brands</option>
          {brands.map((brand) => (
            <option key={brand.id} value={brand.id}>
              {brand.name}
            </option>
          ))}
        </Select>
        <Select aria-label="Status" data-testid="filter-status" value={status} onChange={(event) => setFilter("status", event.target.value)}>
          <option value="">Any status</option>
          {ALL_STATUSES.map((key) => (
            <option key={key} value={key}>
              {statusName(key)}
            </option>
          ))}
        </Select>
        <Select aria-label="Channel" data-testid="filter-channel" value={channel} onChange={(event) => setFilter("channel", event.target.value)}>
          <option value="">Any channel</option>
          {ALL_CHANNELS.map((key) => (
            <option key={key} value={key}>
              {channelName(key)}
            </option>
          ))}
        </Select>
        <Select aria-label="Format" data-testid="filter-format" value={format} onChange={(event) => setFilter("format", event.target.value)}>
          <option value="">Any format</option>
          {ALL_FORMATS.map((key) => (
            <option key={key} value={key}>
              {formatName(key)}
            </option>
          ))}
        </Select>
      </div>

      <div className="mt-5">
        {query.isPending ? (
          <Loading label="Loading posts…" />
        ) : query.error && posts.length === 0 ? (
          <ErrorNote error={query.error} onRetry={() => void query.refetch()} />
        ) : posts.length === 0 ? (
          filtered ? (
            <EmptyState
              testId="library-no-match"
              title="No post matches these filters"
              text="Change a filter or clear them all."
              action={
                <Button variant="secondary" onClick={clear} data-testid="library-clear">
                  Clear filters
                </Button>
              }
            />
          ) : (
            <EmptyState
              testId="library-empty"
              title="No posts yet"
              text="Bring in finished posts from Figma or as files. They appear here with their status."
              action={
                can("editor") ? (
                  <Link to={making ? "/create" : "/add"} className={linkButtonClass("primary")} data-testid="library-create-first">
                    {making ? "Create your first post" : "Add your first post"}
                  </Link>
                ) : undefined
              }
            />
          )
        ) : (
          <>
            <ul className="grid min-w-0 grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4" data-testid="post-grid">
              {posts.map((post) => (
                <PostCard key={post.id} post={post} />
              ))}
            </ul>
            {query.error ? (
              <div className="mt-4">
                <ErrorNote error={query.error} onRetry={() => void query.refetch()} />
              </div>
            ) : null}
            {query.hasNextPage ? (
              <div className="mt-5 flex justify-center">
                <Button variant="secondary" data-testid="library-load-more" loading={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
                  Load more
                </Button>
              </div>
            ) : null}
          </>
        )}
      </div>
    </div>
  );
}
