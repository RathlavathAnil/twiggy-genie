import { useState } from "react";
import { KeyRound, RefreshCw, ShieldCheck, UtensilsCrossed } from "lucide-react";
import {
  ALL_ALLERGENS,
  ALL_CITIES,
  ALL_DIETS,
  type Diet,
  type EvalTokenPayload,
  type UserProfile,
} from "../types";

interface ProfileBarProps {
  apiOnline: boolean;
  apiBaseUrl: string;
  token: string | null;
  profile: UserProfile | null;
  creating: boolean;
  onCreateToken: (payload: EvalTokenPayload) => Promise<void>;
  onResetSession: () => void;
}

export function ProfileBar({
  apiOnline,
  apiBaseUrl,
  token,
  profile,
  creating,
  onCreateToken,
  onResetSession,
}: ProfileBarProps) {
  const [diet, setDiet] = useState<Diet>(profile?.diet ?? "veg");
  const [allergens, setAllergens] = useState<string[]>(profile?.allergens ?? ["peanut"]);
  const [city, setCity] = useState<string>(profile?.city ?? "Bengaluru");
  const [budget, setBudget] = useState<string>(
    profile?.budget != null ? String(profile.budget) : ""
  );
  const [showForm, setShowForm] = useState<boolean>(!token);

  const toggleAllergen = (a: string) => {
    setAllergens((prev) =>
      prev.includes(a) ? prev.filter((item) => item !== a) : [...prev, a]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const parsedBudget = budget.trim() === "" ? null : Number(budget);
    await onCreateToken({
      diet,
      allergens,
      city,
      budget: parsedBudget !== null && Number.isFinite(parsedBudget) ? parsedBudget : null,
    });
    setShowForm(false);
  };

  const maskedToken = token ? `${token.slice(0, 6)}…${token.slice(-4)}` : null;

  return (
    <header className="profile-bar">
      <div className="profile-bar-inner">
        <div className="profile-top">
          <div className="brand">
            <div className="brand-mark">
              <UtensilsCrossed size={18} />
            </div>
            <div>
              <div className="brand-title">Twiggy Genie</div>
              <div className="brand-sub">
                <span className={`status-dot ${apiOnline ? "online" : "offline"}`} />
                <span>
                  {apiOnline ? "Connected" : "Offline"} ·{" "}
                  <span className="mono">{apiBaseUrl}</span>
                </span>
              </div>
            </div>
          </div>

          <div className="profile-active-row">
            {profile && (
              <>
                <span className="badge badge-info mono">
                  <ShieldCheck size={12} /> {profile.user_id}
                </span>
                <span className="badge badge-ok">{profile.diet.toUpperCase()}</span>
                <span className="badge badge-neutral">{profile.city}</span>
                <span className="badge badge-neutral">
                  Budget: {profile.budget != null ? `₹${profile.budget}` : "Unlimited"}
                </span>
                {profile.allergens.length > 0 ? (
                  <span className="badge badge-danger">
                    No: {profile.allergens.join(", ")}
                  </span>
                ) : (
                  <span className="badge badge-neutral">No allergens</span>
                )}
                {maskedToken && (
                  <span className="badge badge-neutral mono" title="Bearer token in session state">
                    <KeyRound size={11} /> {maskedToken}
                  </span>
                )}
              </>
            )}

            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setShowForm((s) => !s)}
            >
              <KeyRound size={13} />
              {token ? (showForm ? "Hide Form" : "New Profile") : "Create Eval Token"}
            </button>

            {token && (
              <button
                type="button"
                className="btn btn-danger btn-sm"
                onClick={() => {
                  onResetSession();
                  setShowForm(true);
                }}
              >
                <RefreshCw size={13} />
                Reset Session
              </button>
            )}
          </div>
        </div>

        {(showForm || !token) && (
          <form className="profile-form" onSubmit={handleSubmit}>
            <div className="field-group">
              <span className="field-label">Diet</span>
              <select
                className="select"
                value={diet}
                onChange={(e) => setDiet(e.target.value as Diet)}
              >
                {ALL_DIETS.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
            </div>

            <div className="field-group">
              <span className="field-label">City</span>
              <select
                className="select"
                value={city}
                onChange={(e) => setCity(e.target.value)}
              >
                {ALL_CITIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>

            <div className="field-group">
              <span className="field-label">Budget ₹</span>
              <input
                className="input"
                type="number"
                min={0}
                placeholder="No cap"
                style={{ width: 96 }}
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
              />
            </div>

            <div className="field-group">
              <span className="field-label">Allergens</span>
              <div className="allergen-picks">
                {ALL_ALLERGENS.map((a) => {
                  const selected = allergens.includes(a);
                  return (
                    <button
                      type="button"
                      key={a}
                      className={`allergen-chip ${selected ? "selected" : ""}`}
                      onClick={() => toggleAllergen(a)}
                    >
                      {a}
                    </button>
                  );
                })}
              </div>
            </div>

            <button type="submit" className="btn btn-primary btn-sm" disabled={creating}>
              <KeyRound size={13} />
              {creating ? "Minting…" : "Mint Eval Token"}
            </button>
          </form>
        )}
      </div>
    </header>
  );
}
