import { useState } from "react";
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
            <span className="brand-mark" aria-hidden="true" />
            <div className="brand-title">Twiggy Genie</div>
            <div className="brand-sub">
              <span className="status-label">
                <span className={`status-square ${apiOnline ? "online" : "offline"}`} />
                {apiOnline ? "API online" : "API offline"}
              </span>
              <span className="meta-sep">/</span>
              <span className="mono">{apiBaseUrl}</span>
            </div>
          </div>

          <div className="profile-active-row">
            {profile && (
              <div className="profile-meta-line">
                <strong className="mono">{profile.user_id}</strong>
                <span className="meta-sep">·</span>
                <span className="eyebrow ok">{profile.diet}</span>
                <span className="meta-sep">·</span>
                <span>{profile.city}</span>
                <span className="meta-sep">·</span>
                <span className="tabular">
                  {profile.budget != null ? `Cap ₹${profile.budget}` : "No budget cap"}
                </span>
                <span className="meta-sep">·</span>
                {profile.allergens.length > 0 ? (
                  <span className="eyebrow danger">
                    Avoid {profile.allergens.join(", ")}
                  </span>
                ) : (
                  <span>No allergens</span>
                )}
                {maskedToken && (
                  <>
                    <span className="meta-sep">·</span>
                    <span className="mono" title="Bearer token in session state">
                      {maskedToken}
                    </span>
                  </>
                )}
              </div>
            )}

            <div className="profile-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setShowForm((s) => !s)}
              >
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
                  Reset Session
                </button>
              )}
            </div>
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
              <span className="field-label">Budget (INR)</span>
              <input
                className="input tabular"
                type="number"
                min={0}
                placeholder="No cap"
                style={{ width: 104 }}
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
                      className={`allergen-option ${selected ? "selected" : ""}`}
                      onClick={() => toggleAllergen(a)}
                    >
                      {a}
                    </button>
                  );
                })}
              </div>
            </div>

            <button type="submit" className="btn btn-primary" disabled={creating}>
              {creating ? "Minting…" : "Mint Eval Token"}
            </button>
          </form>
        )}
      </div>
    </header>
  );
}
