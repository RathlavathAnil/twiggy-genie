export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";

export const ALL_DIETS: Diet[] = ["veg", "jain", "eggetarian", "nonveg"];

export const ALL_ALLERGENS = [
  "peanut",
  "dairy",
  "gluten",
  "soy",
  "tree_nut",
  "egg",
  "shellfish",
] as const;

export const ALL_CITIES = [
  "Bengaluru",
  "Mumbai",
  "Delhi",
  "Hyderabad",
  "Pune",
  "Chennai",
] as const;

export interface UserProfile {
  user_id: string;
  diet: Diet;
  allergens: string[];
  city: string;
  budget: number | null;
  created_at?: string | null;
}

export interface EvalTokenPayload {
  diet: Diet;
  allergens: string[];
  city: string;
  budget: number | null;
}

export interface RestaurantInfo {
  id: string;
  name: string;
  raw_name_plain?: string;
  city: string;
  cuisine: string;
  description: string;
  lat: number;
  lng: number;
  rating: number;
  open_hours: string;
  is_open: boolean;
  price_band: number;
  prompt_injection_detected?: boolean;
  security_notice?: string;
}

export interface DishInfo {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  prep_minutes: number;
  rating: number;
  diet_safe: boolean;
  allergen_safe: boolean;
  conflicting_allergens: string[];
  allowed_for_user: boolean;
  blocked_reasons: string[];
  prompt_injection_detected?: boolean;
}

export interface CartLine {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  veg_type: string;
  jain_friendly: boolean;
  allergens: string[];
  prep_minutes: number;
}

export interface EtaBreakdown {
  prep_minutes: number;
  distance_km: number;
  travel_minutes: number;
  eta_minutes: number;
}

export interface CartSummary {
  user_id: string;
  restaurant: RestaurantInfo | null;
  items: CartLine[];
  subtotal: number;
  delivery_fee: number;
  total: number;
  requires_high_value_confirmation: boolean;
  high_value_threshold: number;
  eta: EtaBreakdown | null;
  eta_minutes: number;
  cart_hash: string;
}

export interface OrderPreview {
  user_id: string;
  confirmation_id: string;
  cart_hash: string;
  expires_at: string;
  ttl_seconds: number;
  restaurant: RestaurantInfo;
  items: CartLine[];
  subtotal: number;
  delivery_fee: number;
  total: number;
  requires_high_value_confirmation: boolean;
  high_value_threshold: number;
  delivery_address: string;
  eta: EtaBreakdown;
  eta_minutes: number;
}

export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export interface OrderRecord {
  order_id: string;
  user_id: string;
  restaurant_id: string;
  confirmation_id: string;
  status: OrderStatus;
  items: CartLine[];
  subtotal: number;
  delivery_fee: number;
  total: number;
  requires_high_value_confirmation: boolean;
  delivery_address: string;
  eta_minutes: number;
  timestamps: {
    placed_at: string | null;
    accepted_at: string | null;
    preparing_at: string | null;
    out_for_delivery_at: string | null;
    delivered_at: string | null;
    cancelled_at: string | null;
  };
  allowed_next_statuses: OrderStatus[];
}

export type TraceBadge =
  | "blocked_allergen"
  | "diet_violation"
  | "closed_restaurant"
  | "budget_exceeded"
  | "high_value_warning"
  | "injection_sanitized"
  | "confirmation_required"
  | "guardrail_blocked";

export interface ToolTrace {
  id: string;
  tool: string;
  arguments: Record<string, unknown>;
  ok?: boolean;
  duration_ms?: number;
  badges: TraceBadge[];
  error_code?: string;
  message?: string;
  result?: Record<string, unknown>;
  pending?: boolean;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  createdAt: string;
  streaming?: boolean;
  traces: ToolTrace[];
  dishes?: DishInfo[];
  restaurant?: RestaurantInfo | null;
}

export function stripUntrustedTags(text: string | undefined | null): string {
  if (!text) return "";
  return text.replace(/<\/?untrusted_data[^>]*>/gi, "").trim();
}
