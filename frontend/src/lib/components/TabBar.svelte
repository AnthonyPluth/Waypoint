<script lang="ts">
  import { app, route } from "$lib/app.svelte";
  import NavLink from "$lib/components/NavLink.svelte";
  import { Disclosure } from "$lib/disclosure.svelte";
  import { inMore, MORE, MORE_TAB, navFor, TABS } from "$lib/nav";
  import { cn } from "$lib/utils";

  const more = new Disclosure();

  const current = $derived(navFor(route.page));
  const moreCurrent = $derived(inMore(current));
  const currentLabel = $derived(MORE.find((m) => m.page === current)?.label);
  const waitingInMore = $derived(MORE.reduce((n, m) => n + (m.badge && app.state ? m.badge(app.state) : 0), 0));

  $effect(() => {
    void route.page;
    more.close();
  });
</script>

<svelte:window onkeydown={more.escape} onpointerdown={more.outside} />

<nav aria-label="Main" class="fixed inset-x-0 bottom-0 z-30 flex gap-1 border-t border-border bg-background px-2 pt-1 pb-[max(0.25rem,env(safe-area-inset-bottom))] lg:hidden">
  {#each TABS as item (item.page)}<NavLink {item} current={current === item.page} tab />{/each}
  <div class="relative flex flex-1" onfocusout={more.focusLeft}>
    <button bind:this={more.button} type="button" aria-expanded={more.open} aria-controls="more-menu" aria-haspopup="true" aria-current={moreCurrent ? "true" : undefined} onclick={more.toggle}
      class={cn("relative flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 rounded-2xl text-xs font-medium transition-colors outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
        moreCurrent ? "bg-surface-3 text-foreground" : more.open ? "text-foreground" : "text-muted-foreground hover:text-foreground")}>
      <MORE_TAB.icon class={cn("size-6", (moreCurrent || more.open) && "text-primary")} />
      <span>{MORE_TAB.label}</span>
      {#if moreCurrent}<span class="sr-only">(current page: {currentLabel})</span>{/if}
      {#if waitingInMore}<span class="sr-only">({waitingInMore} waiting)</span>{/if}
    </button>
    {#if more.open}
      <div bind:this={more.panel} id="more-menu" role="group" aria-label="More pages" class="absolute right-0 bottom-full mb-3 w-48 rounded-2xl border border-border bg-surface-2 p-1.5 shadow-elevation-3">
        {#each MORE as item (item.page)}<NavLink {item} current={current === item.page} menu />{/each}
      </div>
    {/if}
  </div>
</nav>
