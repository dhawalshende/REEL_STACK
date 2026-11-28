// Layer 8: Private Telegram Bot Webhook -> Supabase `pending_reels` queue
//
// Required Supabase Edge Function Secrets:
//   TELEGRAM_BOT_TOKEN         - From @BotFather
//   ALLOWED_TELEGRAM_USER_ID   - Your numeric Telegram user ID (from @userinfobot)
//   TELEGRAM_WEBHOOK_SECRET    - Optional random secret string verified via X-Telegram-Bot-Api-Secret-Token
//
// Built-in Supabase Edge Function env vars (injected automatically):
//   SUPABASE_URL
//   SUPABASE_SERVICE_ROLE_KEY

import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "jsr:@supabase/supabase-js@2";

const IG_URL_RE = /https?:\/\/(?:www\.)?instagram\.com\/(?:reel|reels|p)\/([A-Za-z0-9_-]+)\/?(?:\?[^\s]*)?/i;

const BOT_TOKEN = Deno.env.get("TELEGRAM_BOT_TOKEN") ?? "";
const ALLOWED_USER_ID = Deno.env.get("ALLOWED_TELEGRAM_USER_ID") ?? "";
const WEBHOOK_SECRET = Deno.env.get("TELEGRAM_WEBHOOK_SECRET") ?? "";
const SUPABASE_URL = Deno.env.get("SUPABASE_URL") ?? "";
const SUPABASE_SERVICE_ROLE_KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";

const supabase = createClient(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY);

async function replyTelegram(chatId: number, text: string, replyToMessageId?: number): Promise<void> {
  if (!BOT_TOKEN) return;
  await fetch(`https://api.telegram.org/bot${BOT_TOKEN}/sendMessage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      chat_id: chatId,
      text,
      reply_to_message_id: replyToMessageId,
      disable_web_page_preview: true,
    }),
  });
}

function parseInstagramInput(rawText: string): { url: string; reelId: string; notes: string } | null {
  const match = rawText.match(IG_URL_RE);
  if (!match) return null;

  const fullMatch = match[0];
  const reelId = match[1];
  const pathKind = fullMatch.toLowerCase().includes("/p/") ? "p" : "reel";
  const cleanUrl = `https://www.instagram.com/${pathKind}/${reelId}/`;
  const notes = rawText.replace(fullMatch, "").replace(/^\s*[-|:]\s*/, "").trim();

  return { url: cleanUrl, reelId, notes };
}

Deno.serve(async (req: Request) => {
  if (req.method !== "POST") {
    return new Response("OK", { status: 200 });
  }

  if (WEBHOOK_SECRET) {
    const headerSecret = req.headers.get("X-Telegram-Bot-Api-Secret-Token") ?? "";
    if (headerSecret !== WEBHOOK_SECRET) {
      return new Response("Unauthorized", { status: 401 });
    }
  }

  let update: Record<string, unknown>;
  try {
    update = await req.json();
  } catch {
    return new Response("Bad Request", { status: 400 });
  }

  const msg = (update.message ?? update.edited_message) as Record<string, unknown> | undefined;
  if (!msg) {
    return new Response("OK", { status: 200 });
  }

  const chat = msg.chat as Record<string, unknown> | undefined;
  const from = msg.from as Record<string, unknown> | undefined;
  const chatId = Number(chat?.id ?? 0);
  const senderId = String(from?.id ?? "");
  const messageId = Number(msg.message_id ?? 0);
  const rawText = String(msg.text ?? msg.caption ?? "").trim();

  if (!chatId || !senderId) {
    return new Response("OK", { status: 200 });
  }

  // Strictly lock bot to the owner's Telegram user ID
  if (ALLOWED_USER_ID && senderId !== ALLOWED_USER_ID) {
    await replyTelegram(chatId, "Private bot — unauthorized user.");
    return new Response("OK", { status: 200 });
  }

  if (!rawText || rawText.startsWith("/start") || rawText.startsWith("/help")) {
    await replyTelegram(
      chatId,
      "Reel Stack ready.\n\nShare any Instagram Reel or Post here (with optional notes or DM link in the same message), or reply to a queued item to attach extra notes/links.",
      messageId,
    );
    return new Response("OK", { status: 200 });
  }

  // Case 1: Message contains an Instagram Reel/Post link -> queue it
  const parsed = parseInstagramInput(rawText);
  if (parsed) {
    const { data: existing } = await supabase
      .from("pending_reels")
      .select("id, user_notes")
      .eq("reel_id", parsed.reelId)
      .eq("status", "pending")
      .maybeSingle();

    if (existing) {
      if (parsed.notes) {
        const merged = [existing.user_notes, parsed.notes].filter(Boolean).join("\n");
        await supabase
          .from("pending_reels")
          .update({ user_notes: merged })
          .eq("id", existing.id);
        await replyTelegram(chatId, `Already queued (${parsed.reelId}) — appended your note.`, messageId);
      } else {
        await replyTelegram(chatId, `Already queued (${parsed.reelId}).`, messageId);
      }
      return new Response("OK", { status: 200 });
    }

    const { error } = await supabase.from("pending_reels").insert({
      reel_id: parsed.reelId,
      url: parsed.url,
      user_notes: parsed.notes,
      status: "pending",
      telegram_message_id: messageId || null,
    });

    if (error) {
      console.error("Insert error:", error);
      await replyTelegram(chatId, "Could not save reel to queue right now.", messageId);
      return new Response("OK", { status: 200 });
    }

    const noteAck = parsed.notes ? "\nWith note attached." : "";
    await replyTelegram(chatId, `Saved (${parsed.reelId}). Queued for Reel Stack.${noteAck}`, messageId);
    return new Response("OK", { status: 200 });
  }

  // Case 2: Reply to a previously sent reel message -> attach extra note / DM link
  const replyTo = msg.reply_to_message as Record<string, unknown> | undefined;
  const replyToId = Number(replyTo?.message_id ?? 0);
  if (replyToId) {
    const { data: target } = await supabase
      .from("pending_reels")
      .select("id, reel_id, user_notes")
      .eq("telegram_message_id", replyToId)
      .eq("status", "pending")
      .maybeSingle();

    if (target) {
      const merged = [target.user_notes, rawText].filter(Boolean).join("\n");
      await supabase.from("pending_reels").update({ user_notes: merged }).eq("id", target.id);
      await replyTelegram(chatId, `Attached to queued reel (${target.reel_id}).`, messageId);
      return new Response("OK", { status: 200 });
    }
  }

  await replyTelegram(
    chatId,
    "No Instagram Reel or Post link found. Share an Instagram URL, or reply directly to a queued item to attach a DM link/note.",
    messageId,
  );
  return new Response("OK", { status: 200 });
});
