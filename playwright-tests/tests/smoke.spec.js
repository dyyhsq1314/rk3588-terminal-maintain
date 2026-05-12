const { test, expect } = require('@playwright/test');

test('node page shows edge computing management module monitoring controls', async ({ page }) => {
  await page.goto('/index.html#/node');

  await expect(page).toHaveTitle(/边缘计算管理模块运维系统/);
  await expect(page.getByText('边缘计算管理模块本体监控')).toBeVisible({ timeout: 15000 });
  await expect(page.getByRole('button', { name: '保存配置' })).toBeVisible();
  await expect(page.getByRole('button', { name: '重新自动识别' })).toBeVisible();
  await expect(page.getByText('软件接入配置')).toBeVisible();
});

test('logs and trace pages keep heavy content folded by default', async ({ page }) => {
  await page.goto('/index.html#/logs');
  await expect(page.getByRole('heading', { name: '软件日志概况' })).toBeVisible({ timeout: 15000 });
  await expect(page.getByText('最近日志已折叠')).toBeVisible();

  await page.goto('/index.html#/trace');
  await expect(page.getByRole('heading', { name: '软件持续运维概况' })).toBeVisible({ timeout: 15000 });
  await expect(page.getByText('追溯时间线已折叠')).toBeVisible();
});

test('upgrade page exposes windows local upgrade actions', async ({ page }) => {
  await page.goto('/index.html#/upgrade');

  await expect(page.getByRole('heading', { name: '软件升级任务概况' })).toBeVisible({ timeout: 15000 });
  await expect(page.getByRole('button', { name: '上传升级包并执行' })).toBeVisible();
  await expect(page.getByRole('button', { name: '执行推理测试' })).toBeVisible();
  await expect(page.getByRole('button', { name: '重启软件' })).toBeVisible();
  await expect(page.getByRole('button', { name: '打包日志' })).toBeVisible();
  await expect(page.getByRole('heading', { name: '本地 ZIP 升级' })).toBeVisible();
});

test('table page exposes csv and excel upload workflow', async ({ page }) => {
  await page.goto('/index.html#/tables');

  await expect(page.getByRole('heading', { name: '表格处理概况' })).toBeVisible();
  await expect(page.getByRole('button', { name: '上传数据表格' })).toBeVisible();
  await expect(page.getByRole('heading', { name: '最新导入摘要' })).toBeVisible();
  await expect(page.getByText('支持类型')).toBeVisible();
});
