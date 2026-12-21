/** Icons: Lucide (ISC), as in the engine (frontend/src/icons.tsx). They draw with the current text colour at 1em, so
 * they sit in a line of text or a button like a letter would; pass `className="size-5"` for another size. */
import type { LucideIcon } from 'lucide-react'

export {
  ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Brush, Check, Cloud, CloudRain, Copy, ExternalLink, Flame, Film, Hand,
  Hexagon, Image, LayoutGrid, Link, Map as MapIcon, Palette, Pencil, Play, RotateCcw, RotateCw, Ruler, Sparkles,
  Spline, SquareDashed, Trash2, Undo2, Upload, User, Users, X, Grid3x3, House, CircleDot, Eye, EyeOff,
  Redo2, MousePointer2, ZoomIn, ZoomOut, Maximize, Plus, Lock, LockOpen, ChevronUp, ChevronDown, Send, Shuffle, Layers,
  Magnet, CopyPlus, Braces, Eraser, PaintBucket, Stamp, Sprout, Star, Route, BrickWall, DoorOpen,
} from 'lucide-react'

export function Icon({ of: Of, className = '', label }: { of: LucideIcon; className?: string; label?: string }) {
  return (
    <Of
      aria-hidden={!label}
      aria-label={label}
      role={label ? 'img' : undefined}
      className={`inline-block size-[1em] shrink-0 align-[-0.125em] ${className}`}
      strokeWidth={2}
    />
  )
}
