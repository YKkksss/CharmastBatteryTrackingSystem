<script lang="ts" setup>
import {
  computed,
  nextTick,
  onDeactivated,
  ref,
  shallowRef,
  useTemplateRef,
  watch,
} from 'vue';
import { RouterLink, useRoute } from 'vue-router';

import { ArrowUp, Download, Search } from '@vben/icons';
import { useEventListener } from '@vueuse/core';
import { Alert, Button, Image } from 'ant-design-vue';

import StaffPage from '#/components/staff-page.vue';
import { $t } from '#/locales';

import { guides } from './guides';

const route = useRoute();
const article = useTemplateRef<HTMLElement>('article');
const activeGuide = computed(
  () => guides.find(({ id }) => id === route.query.guide) ?? guides[0],
);
const picture = shallowRef<{ alt: string; src: string }>();
const previewVisible = ref(false);
const preparingPrint = ref(false);

useEventListener('keydown', ({ key }) => {
  if (key === 'Escape') previewVisible.value = false;
});
onDeactivated(() => (previewVisible.value = false));

watch(
  [article, () => route.hash],
  async ([current, hash], _, onCleanup) => {
    const target = hash && document.getElementById(hash.slice(1));
    if (!current || !target || !current.contains(target)) return;

    let stale = false;
    onCleanup(() => {
      stale = true;
    });
    const precedingImages = [...current.querySelectorAll('img')].filter(
      (image) =>
        image.compareDocumentPosition(target) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    );
    await Promise.all(
      precedingImages.map((image) => image.decode().catch(() => undefined)),
    );
    await new Promise<void>((resolve) =>
      requestAnimationFrame(() => resolve()),
    );
    if (!stale) target.scrollIntoView({ behavior: 'instant', block: 'start' });
  },
  { flush: 'post' },
);

function location(guide: string, hash = '') {
  return { path: route.path, query: { guide }, hash };
}

function figureUrl(file: string) {
  return `${import.meta.env.BASE_URL}tutorial/qr/${file}`;
}

function previewFigure(file: string, alt: string) {
  picture.value = { alt, src: figureUrl(file) };
  previewVisible.value = true;
}

async function printGuide() {
  const current = article.value;
  if (!current || preparingPrint.value) return;
  preparingPrint.value = true;
  try {
    await nextTick();
    await Promise.all(
      Array.from(current.querySelectorAll('img'), (image) =>
        image.decode().catch(() => undefined),
      ),
    );
    if (!current.isConnected) return;
    current.setAttribute('data-print-tutorial', '');
    window.addEventListener(
      'afterprint',
      () => current.removeAttribute('data-print-tutorial'),
      { once: true },
    );
    window.print();
  } finally {
    preparingPrint.value = false;
  }
}
</script>

<template>
  <StaffPage>
    <div v-if="activeGuide" class="tutorial-page">
      <header class="mb-5 flex flex-wrap items-center justify-between gap-4">
        <h1 class="text-[26px] font-semibold leading-tight">
          {{ $t('tutorial.title') }}
        </h1>
        <Button :loading="preparingPrint" @click="printGuide">
          <template #icon>
            <Download aria-hidden="true" class="size-4" />
          </template>
          打印或保存 PDF
        </Button>
      </header>

      <nav
        aria-label="选择交付版本"
        class="mb-6 flex flex-wrap gap-x-6 rounded-lg border border-border bg-card px-4 sm:px-6"
      >
        <RouterLink
          v-for="guide in guides"
          :key="guide.id"
          :aria-current="guide.id === activeGuide.id ? 'page' : undefined"
          :class="
            guide.id === activeGuide.id
              ? 'border-primary font-semibold text-primary'
              : 'border-transparent text-muted-foreground hover:text-foreground'
          "
          :to="location(guide.id)"
          class="inline-flex items-center border-b-2 px-1 py-3.5 text-sm focus-visible:outline-primary"
        >
          {{ guide.title }}
        </RouterLink>
      </nav>

      <div class="tutorial-layout">
        <nav
          id="tutorial-directory"
          :key="activeGuide.id"
          aria-labelledby="tutorial-directory-title"
          class="tutorial-directory rounded-lg border border-border bg-card p-4"
        >
          <h2
            id="tutorial-directory-title"
            class="mb-2 px-2 text-sm font-semibold"
          >
            本页目录
          </h2>
          <ol
            class="m-0 grid list-none gap-1 p-0 sm:grid-cols-2 xl:grid-cols-1"
          >
            <li v-for="section in activeGuide.sections" :key="section.id">
              <RouterLink
                :aria-current="
                  route.hash === `#${activeGuide.id}-${section.id}`
                    ? 'location'
                    : undefined
                "
                :to="
                  location(activeGuide.id, `#${activeGuide.id}-${section.id}`)
                "
                class="block rounded-md px-2 py-2 text-sm leading-5 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-primary aria-[current=location]:bg-primary/10 aria-[current=location]:font-medium aria-[current=location]:text-primary"
              >
                {{ section.title }}
              </RouterLink>
            </li>
          </ol>
        </nav>

        <article
          :key="activeGuide.id"
          ref="article"
          class="tutorial-article min-w-0 rounded-lg border border-border bg-card"
        >
          <header class="px-5 py-6 sm:px-8 sm:py-8">
            <h2 class="text-2xl font-semibold tracking-tight">
              {{ activeGuide.title }}
            </h2>
            <p
              class="m-0 mt-3 max-w-[72ch] text-sm leading-7 text-muted-foreground"
            >
              {{ activeGuide.summary }}
            </p>
          </header>

          <section
            v-for="section in activeGuide.sections"
            :id="`${activeGuide.id}-${section.id}`"
            :key="section.id"
            :aria-labelledby="`heading-${activeGuide.id}-${section.id}`"
            class="tutorial-section border-t border-border px-5 py-6 sm:px-8 sm:py-8"
          >
            <h3
              :id="`heading-${activeGuide.id}-${section.id}`"
              class="mb-4 text-lg font-semibold leading-snug"
            >
              {{ section.title }}
            </h3>

            <div class="max-w-[78ch] space-y-3 text-sm leading-7">
              <p
                v-for="paragraph in section.paragraphs"
                :key="paragraph"
                class="m-0"
              >
                {{ paragraph }}
              </p>

              <ol
                v-if="section.actions?.length"
                class="m-0 list-decimal space-y-2 pl-5 marker:font-semibold marker:text-primary"
              >
                <li
                  v-for="action in section.actions"
                  :key="action"
                  class="pl-1"
                >
                  {{ action }}
                </li>
              </ol>

              <Alert
                v-if="section.note"
                :message="section.note"
                class="text-sm leading-6"
                show-icon
                type="info"
              />
            </div>

            <figure
              v-for="figure in section.figures"
              :key="figure.file"
              class="tutorial-figure m-0 mt-5 overflow-hidden rounded-lg border border-border bg-muted/35"
            >
              <button
                :aria-label="`放大查看${figure.alt}`"
                class="tutorial-image-button group relative block w-full cursor-zoom-in overflow-hidden focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary"
                type="button"
                @click="previewFigure(figure.file, figure.alt)"
              >
                <img
                  :alt="figure.alt"
                  :loading="preparingPrint || route.hash ? 'eager' : 'lazy'"
                  :src="figureUrl(figure.file)"
                  class="mx-auto block h-auto max-w-full"
                  decoding="async"
                />
                <span
                  class="tutorial-screen-only absolute right-3 bottom-3 grid size-9 place-items-center rounded-md border border-border bg-card text-muted-foreground shadow-sm group-hover:text-primary group-focus-visible:text-primary"
                >
                  <Search aria-hidden="true" class="size-4" />
                </span>
              </button>
              <figcaption
                class="border-t border-border px-4 py-2.5 text-xs leading-5 text-muted-foreground"
              >
                {{ figure.caption }}
              </figcaption>
            </figure>
          </section>

          <footer
            class="tutorial-screen-only border-t border-border px-5 py-4 sm:px-8"
          >
            <RouterLink
              :to="location(activeGuide.id, '#tutorial-directory')"
              class="inline-flex items-center gap-1.5 text-sm font-medium text-primary"
            >
              <ArrowUp aria-hidden="true" class="size-4" />
              返回目录
            </RouterLink>
          </footer>
        </article>
      </div>

      <Image
        v-if="picture"
        :alt="picture.alt"
        :preview="{
          visible: previewVisible,
          onVisibleChange: (visible) => (previewVisible = visible),
        }"
        :src="picture.src"
        :wrapper-style="{ display: 'none' }"
      />
    </div>
  </StaffPage>
</template>

<style scoped>
.tutorial-layout {
  display: grid;
  gap: 24px;
  align-items: start;
}

.tutorial-directory,
.tutorial-section {
  scroll-margin-top: 16px;
}

.tutorial-image-button img {
  max-height: min(680px, 72svh);
  object-fit: contain;
}

@media (min-width: 1280px) {
  .tutorial-layout {
    grid-template-columns: 228px minmax(0, 1fr);
  }

  .tutorial-directory {
    position: sticky;
    top: 16px;
    max-height: calc(100dvh - 126px);
    overflow: auto;
  }
}

@media print {
  :global(
    body:has([data-print-tutorial])
      :not(
        [data-print-tutorial],
        [data-print-tutorial] *,
        :has([data-print-tutorial])
      )
  ) {
    display: none !important;
  }

  :global(body:has([data-print-tutorial]) :has([data-print-tutorial])) {
    position: static !important;
    display: block !important;
    width: auto !important;
    max-width: none !important;
    height: auto !important;
    min-height: 0 !important;
    max-height: none !important;
    padding: 0 !important;
    margin: 0 !important;
    overflow: visible !important;
    transform: none !important;
  }

  .tutorial-article {
    color: #171d27;
    background: white;
    border: 0;
  }

  .tutorial-article :is(p, li, figcaption) {
    color: #171d27;
  }

  .tutorial-article :is(h2, h3) {
    break-after: avoid;
  }

  .tutorial-figure {
    break-inside: avoid;
  }

  .tutorial-image-button img {
    width: auto;
    max-height: 150mm;
    margin-inline: auto;
    object-fit: contain;
  }

  .tutorial-screen-only {
    display: none !important;
  }
}
</style>
