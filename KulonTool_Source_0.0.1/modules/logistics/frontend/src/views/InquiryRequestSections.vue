<script setup lang="ts">
import { ElButton, ElInput, ElInputNumber, ElOption, ElSelect } from 'element-plus'
import EmptyState from '../../../../procurement/frontend/src/components/EmptyState.vue'
import InquiryGroup from './InquiryGroup.vue'
import InquiryField from './InquiryField.vue'
import InquiryCustomer from './InquiryCustomer.vue'
import type { CustomerReference, Requirement } from '../quotation'

defineProps<{ cargo: Requirement; readOnly?: boolean; busy?: boolean; transport?: string[] }>()
const emit = defineEmits<{ selectCustomer: [customer: CustomerReference]; manualCustomer: [name: string]; lookupProduct: [] }>()
</script>

<template>
  <InquiryGroup title="客户及运输信息" icon="customer">
    <div class="inquiry-field-grid">
      <InquiryField label="客户名称" :value="cargo.customer" :read-only="readOnly" required>
        <InquiryCustomer :name="cargo.customer" :customer-id="cargo.customer_id" :disabled="busy"
          @selected="emit('selectCustomer', $event)" @manual="emit('manualCustomer', $event)" />
      </InquiryField>
      <InquiryField label="客户标识（可选）" :value="cargo.customer_id" :read-only="readOnly">
        <ElInput v-model="cargo.customer_id" placeholder="选择客户后自动填写" maxlength="128" readonly>
          <template #prefix><i class="logistics-icon icon-tag" aria-hidden="true"></i></template>
        </ElInput>
      </InquiryField>
      <InquiryField label="客户收件人" :value="cargo.recipient" :read-only="readOnly">
        <ElInput v-model="cargo.recipient" maxlength="160" placeholder="可按实际收件信息修改" />
      </InquiryField>
      <InquiryField label="联系电话" :value="cargo.phone" :read-only="readOnly">
        <ElInput v-model="cargo.phone" type="tel" maxlength="80" placeholder="可按实际联系电话修改" />
      </InquiryField>
      <InquiryField label="目的国家或地区" :value="cargo.destination" :read-only="readOnly" required>
        <ElInput v-model="cargo.destination" placeholder="请输入国家或地区" maxlength="160">
          <template #prefix><i class="logistics-icon icon-globe" aria-hidden="true"></i></template>
        </ElInput>
      </InquiryField>
      <InquiryField label="运输方式" :value="cargo.transport || '未指定'" :read-only="readOnly">
        <ElSelect v-model="cargo.transport" placeholder="选填，留空则比较可用方式" aria-label="运输方式" value-on-clear=""
          filterable clearable>
          <template #prefix><i class="logistics-icon icon-truck" aria-hidden="true"></i></template>
          <ElOption v-for="method in transport" :key="method" :label="method" :value="method" />
          <ElOption v-if="cargo.transport && !transport?.includes(cargo.transport)" :label="cargo.transport" :value="cargo.transport" />
        </ElSelect>
      </InquiryField>
      <InquiryField class="inquiry-field-wide" label="客户地址" :value="cargo.address" :read-only="readOnly" required>
        <ElInput v-model="cargo.address" placeholder="请输入客户地址" maxlength="500">
          <template #prefix><i class="logistics-icon icon-location" aria-hidden="true"></i></template>
        </ElInput>
      </InquiryField>
    </div>
  </InquiryGroup>

  <InquiryGroup title="包装及货物信息" icon="box">
    <div class="inquiry-field-grid inquiry-packaging">
      <InquiryField label="包装总箱数" :value="cargo.boxes + ' 箱'" :read-only="readOnly" required>
        <ElInputNumber v-model="cargo.boxes" :min="0" :max="1000000" :precision="0" controls-position="right" />
      </InquiryField>
      <InquiryField label="货物总体积" :value="cargo.volume ? cargo.volume + ' ' + cargo.volume_unit : ''" :read-only="readOnly" required>
        <ElInput v-model="cargo.volume" inputmode="decimal">
          <template #append><select v-model="cargo.volume_unit" aria-label="体积单位"><option>m³</option><option>L</option><option>cm³</option></select></template>
        </ElInput>
      </InquiryField>
      <InquiryField label="货物总重量" :value="cargo.weight ? cargo.weight + ' ' + cargo.weight_unit : ''" :read-only="readOnly" required>
        <ElInput v-model="cargo.weight" inputmode="decimal">
          <template #append><select v-model="cargo.weight_unit" aria-label="重量单位"><option>kg</option><option>g</option><option>t</option></select></template>
        </ElInput>
      </InquiryField>
    </div>
  </InquiryGroup>

  <InquiryGroup title="产品明细" icon="products" :count="cargo.items.length + ' 项'" actions-below>
    <template v-if="!readOnly" #actions>
      <ElButton plain type="primary" :disabled="busy || cargo.items.length >= 100"
        @click="cargo.items.push({ name: '', model: '', quantity: 1 })">
        <i class="logistics-icon icon-add" aria-hidden="true"></i>添加产品
      </ElButton>
      <ElButton :disabled="busy || cargo.items.length >= 100" @click="emit('lookupProduct')">
        <i class="logistics-icon icon-search" aria-hidden="true"></i>查找产品型号
      </ElButton>
    </template>
    <div class="inquiry-product-table-wrap">
      <table class="inquiry-product-table" :class="{ 'is-editable': !readOnly }" aria-label="产品明细">
        <colgroup><col class="product-index" /><col class="product-image" /><col /><col /><col class="product-quantity" /><col v-if="!readOnly" class="product-operation" /></colgroup>
        <thead><tr><th scope="col">序号</th><th scope="col">产品图片</th><th scope="col">产品名称</th><th scope="col">产品型号</th><th scope="col">数量</th><th v-if="!readOnly" scope="col">操作</th></tr></thead>
        <tbody>
          <tr v-for="(item, index) in cargo.items" :key="index">
            <td class="product-row-number">{{ index + 1 }}</td>
            <td class="product-image-cell"><slot name="product-image" :item="item" /></td>
            <template v-if="readOnly">
              <td>{{ item.name || '—' }}</td><td class="product-model">{{ item.model || '—' }}</td><td>{{ item.quantity }}</td>
            </template>
            <template v-else>
              <td><ElInput v-model="item.name" placeholder="产品名称" aria-label="产品名称" maxlength="160" /></td>
              <td><ElInput v-model="item.model" placeholder="型号" aria-label="型号" maxlength="160" /></td>
              <td><ElInputNumber v-model="item.quantity" aria-label="产品数量" :min="0" :max="1000000" :precision="0" controls-position="right" /></td>
              <td><ElButton link type="danger" :disabled="busy" :aria-label="'移除第 ' + (index + 1) + ' 项产品'" @click="cargo.items.splice(index, 1)">
                <i class="logistics-icon icon-delete" aria-hidden="true"></i>移除
              </ElButton></td>
            </template>
          </tr>
          <tr v-if="!cargo.items.length">
            <td :colspan="readOnly ? 5 : 6" class="product-empty-cell">
              <EmptyState class="inquiry-products-empty"
                :title="readOnly ? '暂无产品明细。' : '暂无产品，请添加产品或查找产品型号。'" description="">
                <template #icon><i class="logistics-icon icon-empty" aria-hidden="true"></i></template>
              </EmptyState>
            </td>
          </tr>
        </tbody>
        <tfoot v-if="$slots['legacy-photos']">
          <tr><td :colspan="readOnly ? 5 : 6"><slot name="legacy-photos" /></td></tr>
        </tfoot>
      </table>
    </div>
  </InquiryGroup>

  <InquiryGroup title="特殊运输要求" icon="document">
    <div class="inquiry-field-grid">
      <InquiryField class="inquiry-field-wide" label="备注" :value="cargo.notes" :read-only="readOnly">
        <ElInput v-model="cargo.notes" type="textarea" maxlength="2000" />
      </InquiryField>
      <InquiryField label="外部业务来源" :value="cargo.source" :read-only="readOnly"><ElInput v-model="cargo.source" maxlength="80" /></InquiryField>
      <InquiryField label="外部业务标识" :value="cargo.external_id" :read-only="readOnly"><ElInput v-model="cargo.external_id" maxlength="180" /></InquiryField>
    </div>
  </InquiryGroup>
</template>
