// Mount point on the brand page for the learned notes (spec/ui.md › Later phases › Brand › Learned notes).
// Landed by the contracts slice P2-0 and rendered below the brand's tabs; slice P2-H fills it in. Until then it
// renders nothing and calls no API.
import type { BrandDetail } from "../../../api/types";

export type BrandMemoryProps = { brand: BrandDetail };

export function BrandMemory(_props: BrandMemoryProps) {
  return null;
}
