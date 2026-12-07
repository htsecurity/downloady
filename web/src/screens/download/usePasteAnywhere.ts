import { useEffect, useRef, type RefObject } from "react";

function isEditable(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

/** Pasting while focus is outside any field sends the text to the URL box and focuses it. */
export function usePasteAnywhere(
  inputRef: RefObject<HTMLTextAreaElement | null>,
  onText: (text: string) => void,
): void {
  const handlerRef = useRef(onText);
  useEffect(() => {
    handlerRef.current = onText;
  });
  useEffect(() => {
    const onPaste = (event: ClipboardEvent): void => {
      if (isEditable(event.target)) return;
      const text = event.clipboardData?.getData("text/plain") ?? "";
      if (!text.trim()) return;
      event.preventDefault();
      handlerRef.current(text.trim());
      inputRef.current?.focus();
    };
    document.addEventListener("paste", onPaste);
    return () => document.removeEventListener("paste", onPaste);
  }, [inputRef]);
}
