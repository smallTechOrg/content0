/** A pasted address with its https:// put back: browsers hide it, so people copy links without it. */
export function fullLink(text: string): string {
  const value = text.trim();
  return value && !/^[a-z][a-z0-9+.-]*:/i.test(value) && /^[^\s/]+\.[^\s/]+/.test(value) ? `https://${value}` : value;
}
