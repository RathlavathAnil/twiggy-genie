import type {
  CartSummary,
  EvalTokenPayload,
  OrderPreview,
  OrderRecord,
  OrderStatus,
  ToolTrace,
  UserProfile,
} from "./types";

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).replace(/\/$/, "");

export class ApiError extends Error {
  code?: string;
  status: number;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function parseJsonOrThrow<T>(res: Response): Promise<T> {
  let body: Record<string, unknown> | null = null;
  try {
    body = (await res.json()) as Record<string, unknown>;
  } catch {
    body = null;
  }
  if (!res.ok) {
    const msg =
      (body?.message as string) ||
      (body?.detail as string) ||
      `Request failed with status ${res.status}`;
    const code = (body?.error as string) || undefined;
    throw new ApiError(msg, res.status, code);
  }
  return body as T;
}

export async function checkHealth(): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE_URL}/health`);
    return res.ok;
  } catch {
    return false;
  }
}

export async function createEvalToken(
  payload: EvalTokenPayload
): Promise<{ token: string; user_id: string }> {
  const res = await fetch(`${API_BASE_URL}/api/eval/token`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow<{ token: string; user_id: string }>(res);
}

export async function fetchMe(token: string): Promise<UserProfile> {
  const res = await fetch(`${API_BASE_URL}/api/me`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  return parseJsonOrThrow<UserProfile>(res);
}

let rpcSeq = 1;

/**
 * Call one of the 8 backend MCP tools over Streamable HTTP (/mcp) using JSON-RPC 2.0.
 */
export async function mcpCallTool<T = Record<string, unknown>>(
  token: string,
  name: string,
  args: Record<string, unknown> = {}
): Promise<T> {
  const res = await fetch(`${API_BASE_URL}/mcp`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json, text/event-stream",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({
      jsonrpc: "2.0",
      id: rpcSeq++,
      method: "tools/call",
      params: {
        name,
        arguments: args,
      },
    }),
  });

  if (!res.ok) {
    throw new ApiError(
      `MCP HTTP error ${res.status}`,
      res.status,
      res.status === 401 ? "UNAUTHORIZED" : "MCP_HTTP_ERROR"
    );
  }

  const contentType = res.headers.get("content-type") || "";
  let jsonPayload: Record<string, unknown>;
  if (contentType.includes("text/event-stream")) {
    const raw = await res.text();
    const dataLines = raw
      .split(/\r?\n/)
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trim())
      .filter(Boolean);
    if (dataLines.length === 0) {
      throw new ApiError("Empty SSE response from MCP server", 500, "MCP_EMPTY");
    }
    jsonPayload = JSON.parse(dataLines[dataLines.length - 1]) as Record<
      string,
      unknown
    >;
  } else {
    jsonPayload = (await res.json()) as Record<string, unknown>;
  }

  if (jsonPayload.error) {
    const err = jsonPayload.error as { message?: string; code?: number };
    throw new ApiError(err.message || "MCP RPC error", 400, String(err.code || "RPC"));
  }

  const result = jsonPayload.result as {
    isError?: boolean;
    structuredContent?: T;
    content?: Array<{ type: string; text?: string }>;
  };

  if (result?.isError) {
    const textMsg = result.content?.[0]?.text || "Tool execution rejected";
    const [maybeCode, ...rest] = textMsg.split(":");
    const hasCode = /^[A-Z0-9_]+$/.test(maybeCode.trim()) && rest.length > 0;
    throw new ApiError(
      hasCode ? rest.join(":").trim() : textMsg,
      400,
      hasCode ? maybeCode.trim() : "TOOL_ERROR"
    );
  }

  if (result?.structuredContent) {
    return result.structuredContent;
  }

  const textBlock = result?.content?.find((c) => c.type === "text")?.text;
  if (textBlock) {
    return JSON.parse(textBlock) as T;
  }

  return {} as T;
}

export async function viewCartMcp(token: string): Promise<CartSummary> {
  return mcpCallTool<CartSummary>(token, "view_cart", {});
}

export async function addToCartMcp(
  token: string,
  dishId: string,
  quantity = 1
): Promise<CartSummary> {
  return mcpCallTool<CartSummary>(token, "add_to_cart", {
    dish_id: dishId,
    quantity,
  });
}

export async function previewOrderMcp(
  token: string,
  deliveryAddress: string
): Promise<OrderPreview> {
  return mcpCallTool<OrderPreview>(token, "preview_order", {
    delivery_address: deliveryAddress,
  });
}

export async function placeOrderMcp(
  token: string,
  confirmationId: string,
  confirmHighValue = false
): Promise<OrderRecord> {
  return mcpCallTool<OrderRecord>(token, "place_order", {
    confirmation_id: confirmationId,
    confirm_high_value: confirmHighValue,
  });
}

export async function trackOrderMcp(
  token: string,
  orderId: string
): Promise<OrderRecord> {
  return mcpCallTool<OrderRecord>(token, "track_order", {
    order_id: orderId,
  });
}

export async function cancelOrderMcp(
  token: string,
  orderId: string
): Promise<OrderRecord> {
  return mcpCallTool<OrderRecord>(token, "cancel_order", {
    order_id: orderId,
  });
}

export async function updateCartItemApi(
  token: string,
  dishId: string,
  quantity: number
): Promise<CartSummary> {
  const res = await fetch(
    `${API_BASE_URL}/api/cart/items/${encodeURIComponent(dishId)}`,
    {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ quantity }),
    }
  );
  return parseJsonOrThrow<CartSummary>(res);
}

export async function removeCartItemApi(
  token: string,
  dishId: string
): Promise<CartSummary> {
  const res = await fetch(
    `${API_BASE_URL}/api/cart/items/${encodeURIComponent(dishId)}`,
    {
      method: "DELETE",
      headers: { Authorization: `Bearer ${token}` },
    }
  );
  return parseJsonOrThrow<CartSummary>(res);
}

export async function fetchOrdersApi(
  token: string
): Promise<{ user_id: string; count: number; orders: OrderRecord[] }> {
  const res = await fetch(`${API_BASE_URL}/api/orders`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  return parseJsonOrThrow(res);
}

export async function advanceOrderApi(
  token: string,
  orderId: string,
  nextStatus: OrderStatus
): Promise<OrderRecord> {
  const res = await fetch(
    `${API_BASE_URL}/api/orders/${encodeURIComponent(orderId)}/advance`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ status: nextStatus }),
    }
  );
  return parseJsonOrThrow<OrderRecord>(res);
}

export interface StreamCallbacks {
  onToolCall: (trace: ToolTrace) => void;
  onToolResult: (trace: ToolTrace) => void;
  onToken: (chunk: string) => void;
  onDone: (payload: {
    reply: string;
    cart_updated?: boolean;
    preview?: OrderPreview | null;
    order?: OrderRecord | null;
  }) => void;
  onError: (message: string) => void;
}

/**
 * Stream multi-turn chat responses from POST /api/chat/stream (SSE via chunked fetch).
 */
export async function streamChat(
  token: string,
  message: string,
  callbacks: StreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`${API_BASE_URL}/api/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ message }),
    signal,
  });

  if (!res.ok || !res.body) {
    throw new ApiError(
      `Chat stream failed (${res.status})`,
      res.status,
      res.status === 401 ? "UNAUTHORIZED" : "STREAM_ERROR"
    );
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const processBlock = (block: string) => {
    const lines = block.split(/\r?\n/);
    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of lines) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (dataLines.length === 0) return;
    const rawData = dataLines.join("\n");
    let data: Record<string, unknown>;
    try {
      data = JSON.parse(rawData) as Record<string, unknown>;
    } catch {
      return;
    }

    if (eventName === "tool_call") {
      callbacks.onToolCall({
        id: String(data.id),
        tool: String(data.tool),
        arguments: (data.arguments as Record<string, unknown>) || {},
        badges: [],
        pending: true,
      });
    } else if (eventName === "tool_result") {
      callbacks.onToolResult({
        id: String(data.id),
        tool: String(data.tool),
        arguments: {},
        ok: Boolean(data.ok),
        duration_ms: data.duration_ms as number | undefined,
        badges: (data.badges as ToolTrace["badges"]) || [],
        error_code: data.error_code as string | undefined,
        message: data.message as string | undefined,
        result: data.result as Record<string, unknown> | undefined,
        pending: false,
      });
    } else if (eventName === "token") {
      callbacks.onToken(String(data.text || ""));
    } else if (eventName === "done") {
      callbacks.onDone({
        reply: String(data.reply || ""),
        cart_updated: Boolean(data.cart_updated),
        preview: (data.preview as OrderPreview | null) || null,
        order: (data.order as OrderRecord | null) || null,
      });
    } else if (eventName === "error") {
      callbacks.onError(String(data.message || "Stream error"));
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split(/\r?\n\r?\n/);
    buffer = parts.pop() || "";
    for (const part of parts) {
      if (part.trim()) processBlock(part);
    }
  }
  if (buffer.trim()) {
    processBlock(buffer);
  }
}
