import { useEffect, useRef } from "react";
import { Button } from "@/components/ui/button";
import { ChevronUp, ChevronDown, X } from "lucide-react";

type Props = {
  query: string;
  onSearch: (query: string) => void;
  onClose: () => void;
  matchCount: number;
  currentMatch: number;
  onNext: () => void;
  onPrev: () => void;
};

export function SearchBar({ query, onSearch, onClose, matchCount, currentMatch, onNext, onPrev }: Props) {
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      onClose();
    } else if (e.key === "Enter" && e.shiftKey) {
      e.preventDefault();
      onPrev();
    } else if (e.key === "Enter") {
      e.preventDefault();
      onNext();
    }
  };

  return (
    <div className="flex items-center gap-2 border-b bg-background px-4 py-2">
      <input
        ref={inputRef}
        value={query}
        onChange={(e) => onSearch(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="Search messages..."
        className="flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
      />
      {query && (
        <span className="text-xs text-muted-foreground whitespace-nowrap">
          {matchCount > 0 ? `${currentMatch + 1} of ${matchCount}` : "No results"}
        </span>
      )}
      <Button variant="ghost" size="icon" className="h-6 w-6" onClick={onPrev} disabled={matchCount === 0}>
        <ChevronUp className="h-3 w-3" />
      </Button>
      <Button variant="ghost" size="icon" className="h-6 w-6" onClick={onNext} disabled={matchCount === 0}>
        <ChevronDown className="h-3 w-3" />
      </Button>
      <Button variant="ghost" size="icon" className="h-6 w-6" onClick={onClose}>
        <X className="h-3 w-3" />
      </Button>
    </div>
  );
}
