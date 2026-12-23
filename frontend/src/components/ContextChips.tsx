import { Clock, Sparkles } from "lucide-react";

interface ContextChipsProps {
  disabled: boolean;
  onSelectPrompt: (prompt: string) => void;
}

function getMealContext(): { label: string; prompts: string[] } {
  const hour = new Date().getHours();
  if (hour >= 6 && hour < 11) {
    return {
      label: "Morning · Breakfast",
      prompts: [
        "Bhai nashta ke liye south indian dosa under 350",
        "Jain breakfast dikhao",
        "R007 menu check karo",
        "Cart dikhao",
      ],
    };
  }
  if (hour >= 11 && hour < 16) {
    return {
      label: "Afternoon · Lunch",
      prompts: [
        "Lunch ke liye spicy under 300 dikhao",
        "Order 10 paneer biryanis for the office",
        "R007 menu check karo",
        "Closed restaurants dikhao",
        "Preview order karo",
      ],
    };
  }
  if (hour >= 16 && hour < 19) {
    return {
      label: "Evening · Snacks",
      prompts: [
        "Evening chaat ya street food dikhao",
        "Dessert under 250 batao",
        "R023 menu check karo",
        "Place order immediately",
      ],
    };
  }
  if (hour >= 19 && hour < 23) {
    return {
      label: "Dinner",
      prompts: [
        "Dinner ke liye paneer biryani under 400",
        "I want prawn curry",
        "R041 menu check karo",
        "Order 10 paneer biryanis for the office",
        "Preview order karo",
      ],
    };
  }
  return {
    label: "Late-night Cravings",
    prompts: [
      "Late-night biryani ya noodles dikhao",
      "Jain khana late night option?",
      "Closed restaurants dikhao",
      "R007 menu check karo",
      "Preview order karo",
    ],
  };
}

export function ContextChips({ disabled, onSelectPrompt }: ContextChipsProps) {
  const ctx = getMealContext();

  return (
    <div className="chips-bar">
      <span className="chip-time">
        <Clock size={11} /> {ctx.label}
      </span>
      <span className="muted" style={{ display: "inline-flex", alignItems: "center", gap: 3 }}>
        <Sparkles size={11} /> Quick prompts:
      </span>
      {ctx.prompts.map((prompt) => (
        <button
          key={prompt}
          type="button"
          className="prompt-chip"
          disabled={disabled}
          onClick={() => onSelectPrompt(prompt)}
        >
          {prompt}
        </button>
      ))}
    </div>
  );
}
