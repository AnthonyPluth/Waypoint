export class Disclosure {
  open = $state(false);
  button = $state<HTMLElement>();
  panel = $state<HTMLElement>();

  toggle = (): void => { this.open = !this.open; };
  close = (): void => { this.open = false; };

  escape = (e: KeyboardEvent): void => {
    if (!this.open || e.key !== "Escape") return;
    this.close();
    this.button?.focus();
  };

  outside = (e: Event): void => {
    if (this.open && !this.#holds(e.target as Node)) this.close();
  };

  focusLeft = (e: FocusEvent): void => {
    const next = e.relatedTarget as Node | null;
    if (this.open && next && !this.#holds(next)) this.close();
  };

  #holds(node: Node): boolean {
    return !!this.panel?.contains(node) || !!this.button?.contains(node);
  }
}
