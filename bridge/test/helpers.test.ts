import assert from "node:assert/strict";
import test from "node:test";
import {
  collectOwnJids,
  computeReconnectDelayMs,
  extractContextInfo,
  extractTextFromMessage,
  extractTimestampSeconds,
  normalizeNativeMention,
  unwrapMessageContent,
} from "../src/helpers";

test("unwrapMessageContent unwraps multi-layer ephemeral + viewOnce messages", () => {
  const nested = {
    ephemeralMessage: {
      message: {
        viewOnceMessageV2: {
          message: {
            extendedTextMessage: {
              text: "@Mai กินข้าวยัง",
            },
          },
        },
      },
    },
  };
  const unwrapped = unwrapMessageContent(nested);
  assert.equal(unwrapped?.extendedTextMessage?.text, "@Mai กินข้าวยัง");
  assert.equal(extractTextFromMessage(nested), "@Mai กินข้าวยัง");
});

test("extractTextFromMessage and extractContextInfo support document captions", () => {
  const docMsg = {
    documentWithCaptionMessage: {
      message: {
        documentMessage: {
          caption: "@Mai ช่วยแปลเอกสารนี้",
          contextInfo: {
            mentionedJid: ["15550001111@s.whatsapp.net"],
          },
        },
      },
    },
  };
  assert.equal(extractTextFromMessage(docMsg), "@Mai ช่วยแปลเอกสารนี้");
  assert.deepEqual(extractContextInfo(docMsg)?.mentionedJid, [
    "15550001111@s.whatsapp.net",
  ]);
});

test("normalizeNativeMention supports both phone JIDs and WhatsApp LID JIDs", () => {
  const ownJids = collectOwnJids({
    id: "15551234567:12@s.whatsapp.net",
    lid: "987654321098765:4@lid",
  });

  // Phone-number mention
  assert.equal(
    normalizeNativeMention(
      "@15551234567 กินข้าวยัง",
      ["15551234567@s.whatsapp.net"],
      ownJids
    ),
    "@Mai กินข้าวยัง"
  );

  // Privacy LID mention with trailing comma
  assert.equal(
    normalizeNativeMention(
      "@987654321098765, help",
      ["987654321098765@lid"],
      ownJids
    ),
    "@Mai, help"
  );

  // Mention of another participant leaves body unchanged
  assert.equal(
    normalizeNativeMention(
      "@19998887777 hello",
      ["19998887777@s.whatsapp.net"],
      ownJids
    ),
    "@19998887777 hello"
  );
});

test("extractTimestampSeconds handles numbers, Long-like objects, strings, and nulls", () => {
  assert.equal(extractTimestampSeconds(1700000000), 1700000000);
  assert.equal(
    extractTimestampSeconds({ toNumber: () => 1700000123 }),
    1700000123
  );
  assert.equal(extractTimestampSeconds("1700000456"), 1700000456);
  assert.equal(extractTimestampSeconds(null), null);
  assert.equal(extractTimestampSeconds("not-a-number"), null);
});

test("computeReconnectDelayMs applies capped exponential backoff", () => {
  assert.equal(computeReconnectDelayMs(0), 3000);
  assert.equal(computeReconnectDelayMs(1), 6000);
  assert.equal(computeReconnectDelayMs(2), 12000);
  assert.equal(computeReconnectDelayMs(3), 24000);
  assert.equal(computeReconnectDelayMs(4), 30000);
  assert.equal(computeReconnectDelayMs(10), 30000);
});
