<template>
  <section class="workbench">
    <div class="workbench__hero">
      <p class="workbench__eyebrow">知识制作</p>
      <h2>工作台</h2>
      <p>在工作区中组织资料、加工结果，并交付为知识制品草稿。</p>
    </div>

    <el-empty description="工作区功能正在建设中" :image-size="96">
      <template #description>
        <p class="workbench__empty-text">工作区列表、制作流程和制品草稿交付会在此提供。</p>
      </template>
    </el-empty>
  </section>
</template>

<style scoped>
.workbench {
  min-height: 100%;
  padding: 28px;
}

.workbench__hero {
  padding: 22px 24px;
  border: 1px solid var(--kb-border);
  border-radius: 10px;
  background: var(--kb-bg-card);
}

.workbench__eyebrow {
  margin: 0 0 6px;
  color: var(--kb-accent);
  font-size: 12px;
  font-weight: 600;
}

h2 {
  margin: 0;
  color: var(--kb-text-primary);
  font-size: 22px;
}

.workbench__hero > p:last-child,
.workbench__empty-text {
  color: var(--kb-text-secondary);
}

.workbench__hero > p:last-child {
  margin: 8px 0 0;
}

.workbench :deep(.el-empty) {
  min-height: 320px;
}

.workbench__empty-text {
  margin: 0;
  font-size: 13px;
}
</style>
