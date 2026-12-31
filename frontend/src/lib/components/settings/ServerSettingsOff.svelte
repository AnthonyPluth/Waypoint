<script lang="ts">
  import type { InvalidVariable } from "$lib/api-types";

  let { missing, invalid }: { missing: string[]; invalid: InvalidVariable[] } = $props();

  const before = (i: number) => (i === 0 ? "" : i === missing.length - 1 ? " and " : ", ");
</script>

{#snippet names(tone = "")}{#each missing as name, i (name)}{before(i)}<code class={tone}>{name}</code>{/each}{/snippet}

{#if invalid.length}
  <p class="min-w-0 flex-1 basis-64 text-sm break-words text-signal-ink" role="status">Off.{#each invalid as each (each.variable)}{" "}<code>{each.variable}</code> {each.problem}.{/each}{#if missing.length}{" "}{@render names()} {missing.length > 1 ? "aren’t" : "isn’t"} set.{/if}</p>
{:else if missing.length}
  <p class="min-w-0 flex-1 basis-64 text-sm break-words text-muted-foreground" role="status">Off. Set {@render names("text-foreground")} on the server.</p>
{/if}
