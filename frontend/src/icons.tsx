/** Icons: Lucide (ISC) for actions, game-icons.net (CC BY 3.0, `gameIcons.ts`) for world things. Both draw with the
 * current text colour at 1em by default, so they sit in a line of text or a button like a letter would; pass
 * `className="size-5"` (etc.) for another size. Decorative unless given a `label`. */
import type { LucideIcon } from "lucide-react";
import { GAME_ICONS, type GameIconName } from "./gameIcons";
import { cx } from "./ui";

export {
  Plus, X, Check, RotateCcw, RotateCw, Play, Pencil, ChevronDown, ChevronRight, ChevronUp, ArrowRight, ArrowLeft,
  ExternalLink, Download, Undo2, Monitor, Users, CalendarDays, Sparkles, Search, GitMerge, Trash2, Map as MapIcon,
  CircleAlert, Info, Bot, Mail, Eye, EyeOff, Settings, LayoutGrid, Square, SquareDashed, Lightbulb, Route, FileText,
  Pause, MapPin, Send,
} from "lucide-react";

export function Icon({ of: Of, className, label }: { of: LucideIcon; className?: string; label?: string }) {
  return <Of aria-hidden={!label} aria-label={label} role={label ? "img" : undefined}
    className={cx("inline-block size-[1em] shrink-0 align-[-0.125em]", className)} strokeWidth={2} />;
}

export function GameIcon({ name, className, label }: { name: GameIconName; className?: string; label?: string }) {
  return (
    <svg viewBox="0 0 512 512" aria-hidden={!label} aria-label={label} role={label ? "img" : undefined}
      className={cx("inline-block size-[1em] shrink-0 align-[-0.125em]", className)}>
      <path fill="currentColor" d={GAME_ICONS[name]} />
    </svg>
  );
}
