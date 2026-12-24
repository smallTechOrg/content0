// Add a property (admin): kind, address, optional name and feed address. A website or blog starts its first
// read at once; its row then shows the live progress.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { useState } from "react";

import type { Property, PropertyKind } from "../../api/types";
import { Button, ErrorNote, Field, Select, TextInput, useToast } from "../../ui";
import { propertyApi, propertyKeys } from "./api";
import { ALL_KINDS, isSocial, KIND_NAMES } from "./parts";

const PLACEHOLDERS: Record<PropertyKind, string> = {
  website: "https://www.example.com",
  blog: "https://www.example.com/blog",
  linkedin: "https://www.linkedin.com/company/example",
  x: "https://x.com/example",
  instagram: "https://www.instagram.com/example",
};

function urlProblem(value: string): string | null {
  const text = value.trim();
  if (!text) return "Enter the address.";
  try {
    const parsed = new URL(text);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return "The address must start with http:// or https://.";
  } catch {
    return "Enter a full address, starting with https://.";
  }
  return null;
}

type Props = { brandId: string; onAdded: (property: Property) => void; onCancel: () => void };

export function AddPropertyForm({ brandId, onAdded, onCancel }: Props) {
  const client = useQueryClient();
  const toast = useToast();
  const [kind, setKind] = useState<PropertyKind>("blog");
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");
  const [feed, setFeed] = useState("");
  const [problems, setProblems] = useState<{ url?: string; feed?: string }>({});

  const create = useMutation({
    mutationFn: () =>
      propertyApi.create({
        brand_id: brandId,
        kind,
        url: url.trim(),
        ...(name.trim() ? { name: name.trim() } : {}),
        ...(kind === "blog" && feed.trim() ? { feed_url: feed.trim() } : {}),
      }),
    onSuccess: (property) => {
      void client.invalidateQueries({ queryKey: propertyKeys.list(brandId) });
      toast.show(property.job_id ? `${property.name} added. Reading it now.` : `${property.name} added`, "success");
      onAdded(property);
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const next = { url: urlProblem(url) ?? undefined, feed: kind === "blog" && feed.trim() ? urlProblem(feed) ?? undefined : undefined };
    setProblems(next);
    if (next.url || next.feed) return;
    create.mutate();
  };

  return (
    <form onSubmit={submit} noValidate data-testid="property-form" className="grid min-w-0 gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
      <div className="grid min-w-0 gap-3 sm:grid-cols-2">
        <Field label="Kind" hint={isSocial(kind) ? "Social accounts are not read: import their past posts instead." : "Read from its feed or sitemap."}>
          {(id) => (
            <Select id={id} data-testid="property-kind" value={kind} onChange={(event) => setKind(event.target.value as PropertyKind)}>
              {ALL_KINDS.map((key) => (
                <option key={key} value={key}>
                  {KIND_NAMES[key]}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Address" error={problems.url}>
          {(id) => (
            <TextInput
              id={id}
              type="url"
              inputMode="url"
              data-testid="property-url"
              value={url}
              placeholder={PLACEHOLDERS[kind]}
              onChange={(event) => setUrl(event.target.value)}
            />
          )}
        </Field>
        <Field label="Name (optional)" hint="Without a name, the address is used.">
          {(id) => <TextInput id={id} data-testid="property-name" value={name} maxLength={120} onChange={(event) => setName(event.target.value)} />}
        </Field>
        {kind === "blog" ? (
          <Field label="Feed address (optional)" hint="RSS or Atom. Without it, the feed the page announces is used." error={problems.feed}>
            {(id) => (
              <TextInput id={id} type="url" inputMode="url" data-testid="property-feed" value={feed} placeholder="https://www.example.com/feed.xml" onChange={(event) => setFeed(event.target.value)} />
            )}
          </Field>
        ) : null}
      </div>
      {create.isError ? <ErrorNote error={create.error} testId="property-form-error" /> : null}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" loading={create.isPending} data-testid="property-save">
          Add property
        </Button>
        <Button variant="secondary" onClick={onCancel} data-testid="property-cancel">
          Cancel
        </Button>
      </div>
    </form>
  );
}
