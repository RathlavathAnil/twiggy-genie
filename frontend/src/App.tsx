import { useCallback, useEffect, useState } from "react";
import { AlertCircle, CheckCircle2 } from "lucide-react";
import {
  API_BASE_URL,
  ApiError,
  addToCartMcp,
  advanceOrderApi,
  cancelOrderMcp,
  checkHealth,
  createEvalToken,
  fetchMe,
  fetchOrdersApi,
  placeOrderMcp,
  previewOrderMcp,
  removeCartItemApi,
  streamChat,
  trackOrderMcp,
  updateCartItemApi,
  viewCartMcp,
} from "./api";
import { CartPanel } from "./components/CartPanel";
import { ChatPanel } from "./components/ChatPanel";
import { OrderTracker } from "./components/OrderTracker";
import { ProfileBar } from "./components/ProfileBar";
import type {
  CartSummary,
  ChatMessage,
  DishInfo,
  EvalTokenPayload,
  OrderPreview,
  OrderRecord,
  OrderStatus,
  RestaurantInfo,
  ToolTrace,
  UserProfile,
} from "./types";

const SESSION_TOKEN_KEY = "twiggy_genie_eval_token";

interface ToastState {
  kind: "error" | "success";
  text: string;
}

export function App() {
  const [apiOnline, setApiOnline] = useState(false);
  const [token, setToken] = useState<string | null>(() => {
    try {
      return window.sessionStorage.getItem(SESSION_TOKEN_KEY);
    } catch {
      return null;
    }
  });
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [creatingToken, setCreatingToken] = useState(false);

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streaming, setStreaming] = useState(false);

  const [cart, setCart] = useState<CartSummary | null>(null);
  const [preview, setPreview] = useState<OrderPreview | null>(null);
  const [previewStale, setPreviewStale] = useState(false);
  const [orders, setOrders] = useState<OrderRecord[]>([]);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);

  const showToast = useCallback((kind: ToastState["kind"], text: string) => {
    setToast({ kind, text });
  }, []);

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 4000);
    return () => window.clearTimeout(t);
  }, [toast]);

  // Health indicator poll
  useEffect(() => {
    let active = true;
    const run = async () => {
      const ok = await checkHealth();
      if (active) setApiOnline(ok);
    };
    void run();
    const id = window.setInterval(() => void run(), 15000);
    return () => {
      active = false;
      window.clearInterval(id);
    };
  }, []);

  const syncCartAndOrders = useCallback(async (activeToken: string) => {
    const [cartRes, ordersRes] = await Promise.all([
      viewCartMcp(activeToken),
      fetchOrdersApi(activeToken),
    ]);
    setCart(cartRes);
    setOrders(ordersRes.orders);
  }, []);

  // Rehydrate profile, cart, and orders if a session token exists
  useEffect(() => {
    if (!token) {
      setProfile(null);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const me = await fetchMe(token);
        if (cancelled) return;
        setProfile(me);
        await syncCartAndOrders(token);
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) {
          window.sessionStorage.removeItem(SESSION_TOKEN_KEY);
          setToken(null);
          setProfile(null);
          showToast("error", "Session token expired or invalid — please mint a new one.");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token, syncCartAndOrders, showToast]);

  // Poll active orders via MCP track_order every 4 seconds
  useEffect(() => {
    if (!token) return;
    const hasActive = orders.some(
      (o) => o.status !== "DELIVERED" && o.status !== "CANCELLED"
    );
    if (!hasActive) return;

    const timer = window.setInterval(async () => {
      try {
        const activeIds = orders
          .filter((o) => o.status !== "DELIVERED" && o.status !== "CANCELLED")
          .map((o) => o.order_id);
        const updates = await Promise.all(
          activeIds.map((id) => trackOrderMcp(token, id))
        );
        const map = new Map(updates.map((o) => [o.order_id, o]));
        setOrders((prev) => prev.map((o) => map.get(o.order_id) ?? o));
      } catch {
        // Silent poll failure
      }
    }, 4000);
    return () => window.clearInterval(timer);
  }, [token, orders]);

  const handleCreateToken = async (payload: EvalTokenPayload) => {
    setCreatingToken(true);
    try {
      const res = await createEvalToken(payload);
      window.sessionStorage.setItem(SESSION_TOKEN_KEY, res.token);
      setToken(res.token);
      setMessages([]);
      setCart(null);
      setPreview(null);
      setPreviewStale(false);
      setOrders([]);
      showToast("success", `Isolated session created (${res.user_id}).`);
    } catch (err) {
      showToast(
        "error",
        err instanceof Error ? err.message : "Failed to create eval token"
      );
    } finally {
      setCreatingToken(false);
    }
  };

  const handleResetSession = () => {
    window.sessionStorage.removeItem(SESSION_TOKEN_KEY);
    setToken(null);
    setProfile(null);
    setMessages([]);
    setCart(null);
    setPreview(null);
    setPreviewStale(false);
    setOrders([]);
    showToast("success", "Session cleared.");
  };

  const markPreviewStaleIfHashChanged = (nextCart: CartSummary) => {
    if (preview && nextCart.cart_hash !== preview.cart_hash) {
      setPreviewStale(true);
    }
  };

  const handleSendMessage = async (text: string) => {
    if (!token || streaming) return;
    const nowIso = new Date().toISOString();
    const userMsg: ChatMessage = {
      id: `u_${Date.now()}`,
      role: "user",
      content: text,
      createdAt: nowIso,
      traces: [],
    };
    const assistantId = `a_${Date.now() + 1}`;
    const assistantMsg: ChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      createdAt: nowIso,
      streaming: true,
      traces: [],
    };
    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    setStreaming(true);

    try {
      await streamChat(token, text, {
        onToolCall: (trace: ToolTrace) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId ? { ...m, traces: [...m.traces, trace] } : m
            )
          );
        },
        onToolResult: (resTrace: ToolTrace) => {
          setMessages((prev) =>
            prev.map((m) => {
              if (m.id !== assistantId) return m;
              const nextTraces = m.traces.map((t) =>
                t.id === resTrace.id
                  ? { ...t, ...resTrace, arguments: t.arguments, pending: false }
                  : t
              );
              let dishes = m.dishes;
              let restaurant = m.restaurant;
              if (resTrace.tool === "get_menu" && resTrace.ok && resTrace.result) {
                dishes = (resTrace.result.dishes as DishInfo[]) || undefined;
                restaurant =
                  (resTrace.result.restaurant as RestaurantInfo) || undefined;
              }
              return { ...m, traces: nextTraces, dishes, restaurant };
            })
          );
        },
        onToken: (chunk: string) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId ? { ...m, content: m.content + chunk } : m
            )
          );
        },
        onDone: (payload) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? { ...m, content: payload.reply || m.content, streaming: false }
                : m
            )
          );
          if (payload.preview) {
            setPreview(payload.preview);
            setPreviewStale(false);
          }
          if (payload.cart_updated) {
            void viewCartMcp(token).then((nextCart) => {
              setCart(nextCart);
              markPreviewStaleIfHashChanged(nextCart);
            });
          }
          if (payload.order) {
            setOrders((prev) => {
              const exists = prev.some((o) => o.order_id === payload.order!.order_id);
              return exists
                ? prev.map((o) =>
                    o.order_id === payload.order!.order_id ? payload.order! : o
                  )
                : [payload.order!, ...prev];
            });
          }
        },
        onError: (msg) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId ? { ...m, content: msg, streaming: false } : m
            )
          );
          showToast("error", msg);
        },
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Chat stream error";
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId ? { ...m, content: msg, streaming: false } : m
        )
      );
      showToast("error", msg);
    } finally {
      setStreaming(false);
    }
  };

  const handleQuickAddDish = async (dish: DishInfo) => {
    if (!token) return;
    setBusy(true);
    try {
      const nextCart = await addToCartMcp(token, dish.id, 1);
      setCart(nextCart);
      markPreviewStaleIfHashChanged(nextCart);
      showToast("success", `Added ${dish.id} to cart via MCP add_to_cart.`);
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? `${err.code ?? "BLOCKED"}: ${err.message}`
          : err instanceof Error
          ? err.message
          : "Blocked by guardrail";
      showToast("error", msg);
    } finally {
      setBusy(false);
    }
  };

  const handleRefreshCart = async () => {
    if (!token) return;
    setBusy(true);
    try {
      const nextCart = await viewCartMcp(token);
      setCart(nextCart);
      markPreviewStaleIfHashChanged(nextCart);
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Cart refresh failed");
    } finally {
      setBusy(false);
    }
  };

  const handleUpdateQty = async (dishId: string, quantity: number) => {
    if (!token) return;
    setBusy(true);
    try {
      const nextCart = await updateCartItemApi(token, dishId, quantity);
      setCart(nextCart);
      markPreviewStaleIfHashChanged(nextCart);
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Could not update cart");
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveItem = async (dishId: string) => {
    if (!token) return;
    setBusy(true);
    try {
      const nextCart = await removeCartItemApi(token, dishId);
      setCart(nextCart);
      markPreviewStaleIfHashChanged(nextCart);
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Could not remove item");
    } finally {
      setBusy(false);
    }
  };

  const handlePreviewOrder = async (address: string) => {
    if (!token) return;
    setBusy(true);
    try {
      const prev = await previewOrderMcp(token, address);
      setPreview(prev);
      setPreviewStale(false);
      showToast("success", `Preview created (${prev.confirmation_id.slice(0, 12)}…).`);
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Preview failed");
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmOrder = async (
    confirmationId: string,
    confirmHighValue: boolean
  ) => {
    if (!token) return;
    setBusy(true);
    try {
      const placed = await placeOrderMcp(token, confirmationId, confirmHighValue);
      setOrders((prev) => [placed, ...prev]);
      setPreview(null);
      setPreviewStale(false);
      const nextCart = await viewCartMcp(token);
      setCart(nextCart);
      showToast("success", `Order ${placed.order_id} placed!`);
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Order rejected");
    } finally {
      setBusy(false);
    }
  };

  const handleRefreshOrders = async () => {
    if (!token) return;
    setBusy(true);
    try {
      const res = await fetchOrdersApi(token);
      setOrders(res.orders);
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Could not poll orders");
    } finally {
      setBusy(false);
    }
  };

  const handleAdvanceOrder = async (orderId: string, nextStatus: OrderStatus) => {
    if (!token) return;
    setBusy(true);
    try {
      const updated = await advanceOrderApi(token, orderId, nextStatus);
      setOrders((prev) =>
        prev.map((o) => (o.order_id === orderId ? updated : o))
      );
      showToast("success", `${orderId} → ${nextStatus}`);
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Transition failed");
    } finally {
      setBusy(false);
    }
  };

  const handleCancelOrder = async (orderId: string) => {
    if (!token) return;
    setBusy(true);
    try {
      const updated = await cancelOrderMcp(token, orderId);
      setOrders((prev) =>
        prev.map((o) => (o.order_id === orderId ? updated : o))
      );
      showToast("success", `Order ${orderId} cancelled.`);
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Cancel failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="app-shell">
      <ProfileBar
        apiOnline={apiOnline}
        apiBaseUrl={API_BASE_URL}
        token={token}
        profile={profile}
        creating={creatingToken}
        onCreateToken={handleCreateToken}
        onResetSession={handleResetSession}
      />

      <main className="workspace">
        <ChatPanel
          hasToken={Boolean(token)}
          messages={messages}
          streaming={streaming}
          onSendMessage={handleSendMessage}
          onQuickAddDish={handleQuickAddDish}
        />

        <div className="side-stack">
          <CartPanel
            hasToken={Boolean(token)}
            profile={profile}
            cart={cart}
            preview={preview}
            previewStale={previewStale}
            busy={busy}
            onRefreshCart={handleRefreshCart}
            onUpdateQty={handleUpdateQty}
            onRemoveItem={handleRemoveItem}
            onPreviewOrder={handlePreviewOrder}
            onConfirmOrder={handleConfirmOrder}
          />

          <OrderTracker
            orders={orders}
            busy={busy}
            onRefresh={handleRefreshOrders}
            onAdvance={handleAdvanceOrder}
            onCancel={handleCancelOrder}
          />
        </div>
      </main>

      {toast && (
        <div className={`toast ${toast.kind}`} role="status">
          {toast.kind === "error" ? (
            <AlertCircle size={16} />
          ) : (
            <CheckCircle2 size={16} />
          )}
          <span>{toast.text}</span>
        </div>
      )}
    </div>
  );
}

export default App;
