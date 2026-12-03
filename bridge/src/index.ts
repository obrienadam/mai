import path from "node:path";
import makeWASocket, {
  DisconnectReason,
  fetchLatestBaileysVersion,
  jidNormalizedUser,
  useMultiFileAuthState,
} from "@whiskeysockets/baileys";
import dotenv from "dotenv";
import pino from "pino";
import qrcode from "qrcode-terminal";
import {
  collectOwnJids,
  computeReconnectDelayMs,
  extractContextInfo,
  extractTextFromMessage,
  extractTimestampSeconds,
  normalizeNativeMention,
} from "./helpers";

dotenv.config({ path: path.resolve(__dirname, "../../.env") });
dotenv.config();

const BACKEND_URL = (
  process.env.MAI_BACKEND_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

const MAI_API_KEY = (process.env.MAI_API_KEY || "").trim();
const AUTH_DIR = path.resolve(__dirname, "../auth_info");
const logger = pino({ level: process.env.LOG_LEVEL?.toLowerCase() || "info" });

const WELCOME_TIMEOUT_MS = 5000;
const MESSAGE_TIMEOUT_MS = 25000;

const FALLBACK_WELCOME =
  "Hi everyone! I'm Mai — your Thai ⇄ English cultural translator.\n" +
  "สวัสดีทุกคนค่ะ ใหม่ (Mai) พร้อมช่วยแปลและอธิบายวัฒนธรรมไทย ⇄ อังกฤษนะคะ\n\n" +
  "• @Mai <text> or @ใหม่ <ข้อความ> (or swipe-reply) → Auto-translate Thai ⇄ English\n" +
  "• @Mai to thai / @Mai to en → Force target language\n" +
  "• @Mai isaan on/off or @ใหม่ อีสาน เปิด/ปิด → Toggle Isaan dialect (ภาษาอีสาน)\n" +
  "• @Mai explain / @ใหม่ อธิบาย → Explain cultural nuance & idioms\n" +
  "• @Mai help / @ใหม่ ช่วย → Full command list";

interface BackendMessageResponse {
  should_reply: boolean;
  reply_text: string | null;
}

function buildBackendHeaders(includeJson = false): Record<string, string> {
  const headers: Record<string, string> = {};
  if (includeJson) {
    headers["Content-Type"] = "application/json";
  }
  if (MAI_API_KEY) {
    headers["X-API-Key"] = MAI_API_KEY;
  }
  return headers;
}

async function fetchWelcomeText(): Promise<string> {
  try {
    const res = await fetch(`${BACKEND_URL}/api/welcome`, {
      headers: buildBackendHeaders(false),
      signal: AbortSignal.timeout(WELCOME_TIMEOUT_MS),
    });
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
  chat_id: string;
  sender_id: string;
  sender_name: string | null;
  timestamp: number | null;
}): Promise<BackendMessageResponse> {
  const res = await fetch(`${BACKEND_URL}/api/message`, {
    method: "POST",
    headers: buildBackendHeaders(true),
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(MESSAGE_TIMEOUT_MS),
  });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(`Backend HTTP ${res.status}: ${errText}`);
  }
  return (await res.json()) as BackendMessageResponse;
}

let reconnectAttempt = 0;
let reconnectTimer: NodeJS.Timeout | null = null;
let isShuttingDown = false;
let activeSocket: ReturnType<typeof makeWASocket> | null = null;

function scheduleReconnect(reason: string): void {
  if (isShuttingDown || reconnectTimer) return;
  const delayMs = computeReconnectDelayMs(reconnectAttempt);
  reconnectAttempt += 1;
  logger.warn({ reason, delayMs, attempt: reconnectAttempt }, "Scheduling WhatsApp reconnect.");
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    void startBridge();
  }, delayMs);
}

async function startBridge(): Promise<void> {
  if (isShuttingDown) return;

  try {
    const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
    const { version } = await fetchLatestBaileysVersion();

    const sock = makeWASocket({
      version,
      auth: state,
      logger: pino({ level: "silent" }),
      printQRInTerminal: false,
    });
    activeSocket = sock;

    sock.ev.on("creds.update", saveCreds);

    sock.ev.on("connection.update", (update) => {
      const { connection, lastDisconnect, qr } = update;

      if (qr) {
        console.log("\nScan this QR code in WhatsApp Business → Linked Devices:\n");
        qrcode.generate(qr, { small: true });
      }

      if (connection === "open") {
        reconnectAttempt = 0;
        logger.info(
          { jid: sock.user?.id, lid: sock.user?.lid, backend: BACKEND_URL },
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
          scheduleReconnect(`disconnect:${statusCode ?? "unknown"}`);
        } else {
          logger.error(
            "Session logged out. Delete bridge/auth_info and re-scan QR code."
          );
        }
      }
    });

    sock.ev.on("group-participants.update", async (event) => {
      if (event.action !== "add") return;
      const ownJids = new Set(collectOwnJids(sock.user));
      if (!ownJids.size) return;

      const addedSelf = event.participants.some((participant) =>
        ownJids.has(jidNormalizedUser(participant))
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

      const ownJids = collectOwnJids(sock.user);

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
          ownJids
        );

        try {
          const result = await postToBackend({
            body: normalizedBody,
            quoted_text: quotedText || null,
            is_group: isGroup,
            chat_id: remoteJid,
            sender_id: msg.key.participant || remoteJid,
            sender_name: msg.pushName || null,
            timestamp: extractTimestampSeconds(msg.messageTimestamp),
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
  } catch (err) {
    logger.error({ err }, "Failed to initialize WhatsApp bridge.");
    scheduleReconnect("startup_error");
  }
}

function handleShutdown(signal: string): void {
  if (isShuttingDown) return;
  isShuttingDown = true;
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  logger.info({ signal }, "Shutting down Mai WhatsApp bridge.");
  try {
    activeSocket?.end(undefined);
  } catch {
    // Ignore socket teardown errors during shutdown.
  }
  process.exit(0);
}

process.on("SIGINT", () => handleShutdown("SIGINT"));
process.on("SIGTERM", () => handleShutdown("SIGTERM"));

void startBridge();
