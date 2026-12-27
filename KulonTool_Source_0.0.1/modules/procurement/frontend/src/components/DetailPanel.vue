<script setup lang="ts">defineProps<{ open: boolean; title: string }>()</script>
<template><aside v-if="open" class="detail" :aria-label="title"><h3>{{ title }}</h3><slot /></aside></template>
