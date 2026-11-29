import path from "node:path";
import makeWASocket, {
  DisconnectReason,
  fetchLatestBaileysVersion,
  jidNormalizedUser,
  proto,
  useMultiFileAuthState,
} from "@whiskeysockets/baileys";
import dotenv from "dotenv";
import pino from "pino";
import qrcode from "qrcode-terminal";

dotenv.config({ path: path.resolve(__dirname, "../../.env") });
dotenv.config();

const BACKEND_URL = (
  process.env.MAI_BACKEND_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

const AUTH_DIR = path.resolve(__dirname, "../auth_info");
const logger = pino({ level: process.env.LOG_LEVEL?.toLowerCase() || "info" });

const FALLBACK_WELCOME =
  "Hi everyone! I'm Mai — your Thai ⇄ English cultural translator.\n" +
  "สวัสดีทุกคนค่ะ ใหม่ (Mai) พร้อมช่วยแปลภาษาไทย ⇄ อังกฤษนะคะ\n\n" +
  "• @Mai <text> (or reply with @Mai) → English\n" +
  "• @ใหม่ <ข้อความ> (หรือตอบกลับด้วย @ใหม่) → ภาษาไทย\n" +
  "• @Mai help / @ใหม่ ช่วย → Commands";

interface BackendMessageResponse {
  should_reply: boolean;
  reply_text: string | null;
}

function unwrapMessageContent(
  message: proto.IMessage | null | undefined
): proto.IMessage | null | undefined {
  if (!message) return message;
  return (
    message.ephemeralMessage?.message ??
    message.viewOnceMessage?.message ??
    message.viewOnceMessageV2?.message ??
    message
  );
}

function extractTextFromMessage(
  rawMessage: proto.IMessage | null | undefined
): string {
  const msg = unwrapMessageContent(rawMessage);
  if (!msg) return "";
  return (
    msg.conversation ||
    msg.extendedTextMessage?.text ||
    msg.imageMessage?.caption ||
    msg.videoMessage?.caption ||
    ""
  ).trim();
}

function extractContextInfo(
  rawMessage: proto.IMessage | null | undefined
): proto.IContextInfo | null | undefined {
  const msg = unwrapMessageContent(rawMessage);
  if (!msg) return undefined;
  return (
    msg.extendedTextMessage?.contextInfo ??
    msg.imageMessage?.contextInfo ??
    msg.videoMessage?.contextInfo
  );
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function normalizeNativeMention(
  body: string,
  mentionedJids: string[] | null | undefined,
  ownJid: string
): string {
  if (!ownJid || !mentionedJids?.length) return body;
  const isMentioned = mentionedJids.some(
    (jid) => jidNormalizedUser(jid) === ownJid
  );
  if (!isMentioned) return body;

  const ownNumber = ownJid.split("@")[0];
  if (!ownNumber) return body;
  const nativeTagPattern = new RegExp(
    `@${escapeRegExp(ownNumber)}(?=\\s|$)`,
    "g"
  );
  return body.replace(nativeTagPattern, "@Mai").trim();
}

async function fetchWelcomeText(): Promise<string> {
  try {
    const res = await fetch(`${BACKEND_URL}/api/welcome`);
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const data = (await res.json()) as { welcome_text?: string };
    return data.welcome_text || FALLBACK_WELCOME;
  } catch (err) {
    logger.warn({ err }, "Failed to fetch /api/welcome; using fallback greeting.");
    return FALLBACK_WELCOME;
  }
}

async function postToBackend(payload: {
  body: string;
  quoted_text: string | null;
  is_group: boolean;
}): Promise<BackendMessageResponse> {
  const res = await fetch(`${BACKEND_URL}/api/message`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(`Backend HTTP ${res.status}: ${errText}`);
  }
  return (await res.json()) as BackendMessageResponse;
}

async function startBridge(): Promise<void> {
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
  const { version } = await fetchLatestBaileysVersion();

  const sock = makeWASocket({
    version,
    auth: state,
    logger: pino({ level: "silent" }),
    printQRInTerminal: false,
  });

  sock.ev.on("creds.update", saveCreds);

  sock.ev.on("connection.update", (update) => {
    const { connection, lastDisconnect, qr } = update;

    if (qr) {
      console.log("\nScan this QR code in WhatsApp Business → Linked Devices:\n");
      qrcode.generate(qr, { small: true });
    }

    if (connection === "open") {
      logger.info(
        { jid: sock.user?.id, backend: BACKEND_URL },
        "Mai WhatsApp bridge connected."
      );
    } else if (connection === "close") {
      const statusCode = (
        lastDisconnect?.error as { output?: { statusCode?: number } } | undefined
      )?.output?.statusCode;
      const shouldReconnect = statusCode !== DisconnectReason.loggedOut;
      logger.warn(
        { statusCode, shouldReconnect },
        "WhatsApp connection closed."
      );
      if (shouldReconnect) {
        setTimeout(() => {
          void startBridge();
        }, 3000);
      } else {
        logger.error(
          "Session logged out. Delete bridge/auth_info and re-scan QR code."
        );
      }
    }
  });

  sock.ev.on("group-participants.update", async (event) => {
    if (event.action !== "add" || !sock.user?.id) return;
    const ownJid = jidNormalizedUser(sock.user.id);
    const addedSelf = event.participants.some(
      (participant) => jidNormalizedUser(participant) === ownJid
    );
    if (!addedSelf) return;

    try {
      const welcomeText = await fetchWelcomeText();
      await sock.sendMessage(event.id, { text: welcomeText });
      logger.info({ groupJid: event.id }, "Sent welcome message to new group.");
    } catch (err) {
      logger.error(
        { err, groupJid: event.id },
        "Failed to send group welcome message."
      );
    }
  });

  sock.ev.on("messages.upsert", async ({ messages, type }) => {
    if (type !== "notify") return;

    const ownJid = sock.user?.id ? jidNormalizedUser(sock.user.id) : "";

    for (const msg of messages) {
      const remoteJid = msg.key.remoteJid;
      if (!remoteJid || remoteJid === "status@broadcast" || msg.key.fromMe) {
        continue;
      }

      const rawBody = extractTextFromMessage(msg.message);
      if (!rawBody) continue;

      const contextInfo = extractContextInfo(msg.message);
      const quotedText = extractTextFromMessage(contextInfo?.quotedMessage);
      const isGroup = remoteJid.endsWith("@g.us");

      const normalizedBody = normalizeNativeMention(
        rawBody,
        contextInfo?.mentionedJid,
        ownJid
      );

      try {
        const result = await postToBackend({
          body: normalizedBody,
          quoted_text: quotedText || null,
          is_group: isGroup,
        });

        if (result.should_reply && result.reply_text) {
          await sock.sendMessage(
            remoteJid,
            { text: result.reply_text },
            { quoted: msg }
          );
        }
      } catch (err) {
        logger.error(
          { err, remoteJid, isGroup },
          "Error processing inbound WhatsApp message."
        );
      }
    }
  });
}

void startBridge();
