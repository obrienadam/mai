import { jidNormalizedUser, proto } from "@whiskeysockets/baileys";

export interface MinimalBotUser {
  id?: string | null;
  lid?: string | null;
}

export function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function unwrapMessageContent(
  message: proto.IMessage | null | undefined
): proto.IMessage | null | undefined {
  let current = message;
  for (let depth = 0; depth < 5 && current; depth++) {
    const next =
      current.ephemeralMessage?.message ??
      current.viewOnceMessage?.message ??
      current.viewOnceMessageV2?.message ??
      current.viewOnceMessageV2Extension?.message ??
      current.documentWithCaptionMessage?.message;
    if (!next) break;
    current = next;
  }
  return current;
}

export function extractTextFromMessage(
  rawMessage: proto.IMessage | null | undefined
): string {
  const msg = unwrapMessageContent(rawMessage);
  if (!msg) return "";
  return (
    msg.conversation ||
    msg.extendedTextMessage?.text ||
    msg.imageMessage?.caption ||
    msg.videoMessage?.caption ||
    msg.documentMessage?.caption ||
    ""
  ).trim();
}

export function extractContextInfo(
  rawMessage: proto.IMessage | null | undefined
): proto.IContextInfo | null | undefined {
  const msg = unwrapMessageContent(rawMessage);
  if (!msg) return undefined;
  return (
    msg.extendedTextMessage?.contextInfo ??
    msg.imageMessage?.contextInfo ??
    msg.videoMessage?.contextInfo ??
    msg.documentMessage?.contextInfo
  );
}

export function collectOwnJids(user: MinimalBotUser | null | undefined): string[] {
  if (!user) return [];
  const jids = new Set<string>();
  if (user.id) {
    const normalized = jidNormalizedUser(user.id);
    if (normalized) jids.add(normalized);
  }
  if (user.lid) {
    const normalized = jidNormalizedUser(user.lid);
    if (normalized) jids.add(normalized);
  }
  return Array.from(jids);
}

export function normalizeNativeMention(
  body: string,
  mentionedJids: string[] | null | undefined,
  ownJidOrJids: string | string[]
): string {
  const ownJids = (Array.isArray(ownJidOrJids) ? ownJidOrJids : [ownJidOrJids])
    .filter(Boolean)
    .map((jid) => jidNormalizedUser(jid));

  if (!ownJids.length || !mentionedJids?.length) return body;

  const ownSet = new Set(ownJids);
  const isMentioned = mentionedJids.some((jid) =>
    ownSet.has(jidNormalizedUser(jid))
  );
  if (!isMentioned) return body;

  let normalized = body;
  for (const jid of ownSet) {
    const userPart = jid.split("@")[0];
    if (!userPart) continue;
    const nativeTagPattern = new RegExp(
      `@${escapeRegExp(userPart)}(?=$|\\s|[:,;])`,
      "g"
    );
    normalized = normalized.replace(nativeTagPattern, "@Mai");
  }
  return normalized.trim();
}

export function extractTimestampSeconds(rawTimestamp: unknown): number | null {
  if (rawTimestamp == null) return null;
  if (typeof rawTimestamp === "number") {
    return Number.isFinite(rawTimestamp) ? rawTimestamp : null;
  }
  if (
    typeof rawTimestamp === "object" &&
    "toNumber" in rawTimestamp &&
    typeof (rawTimestamp as { toNumber: () => number }).toNumber === "function"
  ) {
    const val = (rawTimestamp as { toNumber: () => number }).toNumber();
    return Number.isFinite(val) ? val : null;
  }
  const num = Number(rawTimestamp);
  return Number.isFinite(num) ? num : null;
}

export function computeReconnectDelayMs(
  attempt: number,
  baseMs = 3000,
  maxMs = 30000
): number {
  const safeAttempt = Math.max(0, attempt);
  return Math.min(maxMs, baseMs * Math.pow(2, safeAttempt));
}
