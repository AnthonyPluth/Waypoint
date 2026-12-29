<script lang="ts">
  import type { InvalidVariable } from "$lib/api-types";

  let { off, turn, missing, invalid }: { off: string; turn: "it" | "them"; missing: string[]; invalid: InvalidVariable[] } = $props();

  const WHERE = "in Infisical or the server’s environment, then restart Waypoint.";
  const before = (i: number) => (i === 0 ? "" : i === missing.length - 1 ? " and " : ", ");
</script>

{#snippet names(tone = "")}{#each missing as name, i (name)}{before(i)}<code class={tone}>{name}</code>{/each}{/snippet}

{#if invalid.length}
  <p class="rounded-lg bg-signal-soft p-3 text-sm break-words text-signal-ink" role="status">{off}: {#each invalid as each, i (each.variable)}{i ? "; " : ""}<code>{each.variable}</code> {each.problem}{/each}.{#if missing.length}{" "}{@render names()} {missing.length > 1 ? "aren’t" : "isn’t"} set.{/if} Correct {invalid.length + missing.length > 1 ? "them" : "it"} {WHERE}</p>
{:else if missing.length}
  <p class="text-sm break-words text-muted-foreground" role="status">{off}. To turn {turn} on, set {@render names("text-foreground")} {WHERE}</p>
{/if}
