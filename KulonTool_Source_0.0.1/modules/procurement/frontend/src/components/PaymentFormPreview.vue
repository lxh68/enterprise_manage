<script setup lang="ts">
import { procurementPerson } from '../procurementPerson'
import { computed } from 'vue'
import { ElDialog } from 'element-plus'
import { amountInWords } from './purchaseAmountDisplay'
const open = defineModel<boolean>({ required: true })
const props = defineProps<{ supplier: string; purchaseNo: string; buyerCode?: string; payment: {
  applicant: string; appliedAt?: string; supplierBankAccount?: string; requestedMethod?: string;
  amount: number; currency: string; note: string; bankMemo?: string
} }>()
const account = computed(() => {
  const value = props.payment.supplierBankAccount || ''
  const split = value.lastIndexOf('；账号：')
  return split < 0 ? [value] : [value.slice(0, split), value.slice(split + 4)]
})
const date = computed(() => {
  const value = new Date(props.payment.appliedAt || '')
  return Number.isFinite(value.getTime()) ? value.toLocaleDateString('zh-CN', { timeZone: 'Asia/Shanghai' }) : ''
})
</script>

<template>
  <ElDialog v-model="open" title="付款申请单预览" width="min(850px, 94vw)" append-to-body destroy-on-close>
    <div class="paper">
      <strong>杭州科伦电子有限公司</strong><br><small>Hangzhou Kulon Electronics Co., Ltd.</small>
      <h2>付款申请单</h2>
      <table aria-label="付款申请单">
        <tbody>
          <tr><th>申请人</th><td>{{ procurementPerson(payment.applicant) }}</td><th>部门</th><td></td><th>申请日期</th><td>{{ date }}</td></tr>
          <tr><th>采购员</th><td>{{ procurementPerson(buyerCode) }}</td><th colspan="2">收款人户名</th><td colspan="2">{{ supplier }}</td></tr>
          <template v-if="account.length === 2">
            <tr><th rowspan="2" colspan="2">发票号码</th><th colspan="2">银行账号</th><td colspan="2">{{ account[1] }}</td></tr>
            <tr><th colspan="2">开户行名称</th><td colspan="2">{{ account[0] }}</td></tr>
          </template>
          <template v-else><tr><th rowspan="2" colspan="2">发票号码</th><th colspan="2" rowspan="2">开户行及账号</th><td colspan="2" rowspan="2">{{ account[0] }}</td></tr><tr></tr></template>
          <tr><th>原因或用途</th><td colspan="5">{{ payment.note }}</td></tr>
          <tr><th>付款方式</th><td colspan="3"><span v-for="method in ['电汇','支票','其他']" :key="method">{{ method }}（{{ payment.requestedMethod === method ? '√' : '　' }}） </span></td><th>要求付款日期</th><td></td></tr>
          <tr><th>小写金额</th><td colspan="2">{{ payment.currency }} {{ payment.amount.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}) }}</td><th>大写金额</th><td colspan="2">{{ amountInWords(payment.amount, payment.currency) }}</td></tr>
          <tr><th>其他要求</th><td colspan="5">{{ payment.bankMemo }}</td></tr>
          <tr><th>直接主管</th><th colspan="2">总经理</th><th>财务</th><th>付款人</th><th>实际付款日期</th></tr>
          <tr><td></td><td colspan="2"></td><td></td><td></td><td></td></tr>
        </tbody>
      </table>
      <p>采购单 {{ purchaseNo }}</p>
    </div>
  </ElDialog>
</template>

<style scoped>
.paper { color:#182323; background:white; overflow:auto; max-height:68vh; }
.paper h2 { text-align:center; font-size:22px; color:inherit; margin:12px 0; }
.paper table { width:100%; min-width:550px; border-collapse:collapse; table-layout:fixed; }
.paper td,.paper th { border:1px solid #677575; padding:8px 5px; height:32px; text-align:center; overflow-wrap:anywhere; }
.paper th { font-weight:600; background:#f6f8f8; }
.paper p { text-align:right; }
</style>
