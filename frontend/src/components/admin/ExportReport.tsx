import { useState, useCallback } from 'react'
import { useMutation } from '@tanstack/react-query'
import {
  Card, Button, Radio, Checkbox, Space, message,
  Row, Col, Typography, Divider, Alert,
} from 'antd'
import {
  ExportOutlined, FileTextOutlined, DownloadOutlined,
  DatabaseOutlined, TeamOutlined, MonitorOutlined,
} from '@ant-design/icons'
import { adminApi } from '../../services/admin'
import { getErrorMessage } from '../../utils/errors'

const { Text, Paragraph } = Typography

const sectionOptions = [
  { label: '用户数据', value: 'users', icon: <TeamOutlined />, desc: '用户列表、角色、状态' },
  { label: '咨询记录', value: 'consultations', icon: <FileTextOutlined />, desc: '所有咨询会话摘要' },
  { label: '知识文档', value: 'knowledge', icon: <DatabaseOutlined />, desc: '文档索引状态、大小' },
  { label: '系统信息', value: 'system', icon: <MonitorOutlined />, desc: '版本、运行时间、环境' },
]

export default function ExportReport() {
  const [format, setFormat] = useState<'json' | 'csv'>('json')
  const [sections, setSections] = useState<string[]>(['users', 'consultations', 'knowledge', 'system'])

  const exportMutation = useMutation({
    mutationFn: (params: { format: 'json' | 'csv'; sections: string[] }) =>
      adminApi.exportReport(params),
    onSuccess: (blob, variables) => {
      // 创建下载链接并延迟释放 ObjectURL，确保浏览器完成读取
      const url = window.URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      const ext = variables.format === 'csv' ? 'csv' : 'json'
      const timestamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)
      link.download = `system_report_${timestamp}.${ext}`
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      setTimeout(() => window.URL.revokeObjectURL(url), 1000)

      message.success('报告导出成功')
    },
    onError: (err) => {
      message.error(getErrorMessage(err, '导出失败'))
    },
  })

  const handleExport = useCallback(() => {
    if (sections.length === 0) {
      message.warning('请至少选择一个导出模块')
      return
    }
    exportMutation.mutate({ format, sections })
  }, [exportMutation, format, sections])

  return (
    <div>
      <Alert
        type="info"
        message="导出系统报告"
        description="将系统数据导出为 JSON 或 CSV 格式文件，可用于数据备份、审计分析或迁移。"
        showIcon
        style={{ marginBottom: '16px', borderRadius: '12px' }}
      />

      <Row gutter={[16, 16]}>
        {/* 格式选择 */}
        <Col xs={24} lg={10}>
          <Card
            title="导出格式"
            size="small"
            style={{ borderRadius: '12px', height: '100%' }}
          >
            <Radio.Group
              value={format}
              onChange={(e) => setFormat(e.target.value)}
              style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}
            >
              <Radio value="json">
                <Space>
                  <FileTextOutlined style={{ color: '#2563eb' }} />
                  <Text strong>JSON</Text>
                  <Text type="secondary" style={{ fontSize: '12px' }}>结构化数据，适合程序处理</Text>
                </Space>
              </Radio>
              <Radio value="csv">
                <Space>
                  <FileTextOutlined style={{ color: '#16a34a' }} />
                  <Text strong>CSV</Text>
                  <Text type="secondary" style={{ fontSize: '12px' }}>表格数据，适合 Excel 查看</Text>
                </Space>
              </Radio>
            </Radio.Group>
          </Card>
        </Col>

        {/* 内容选择 */}
        <Col xs={24} lg={14}>
          <Card
            title="导出内容"
            size="small"
            style={{ borderRadius: '12px', height: '100%' }}
          >
            <Checkbox.Group
              value={sections}
              onChange={(vals) => setSections(vals as string[])}
              style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}
            >
              {sectionOptions.map(opt => (
                <Checkbox key={opt.value} value={opt.value}>
                  <Space>
                    {opt.icon}
                    <Text strong>{opt.label}</Text>
                    <Text type="secondary" style={{ fontSize: '12px' }}>{opt.desc}</Text>
                  </Space>
                </Checkbox>
              ))}
            </Checkbox.Group>
          </Card>
        </Col>
      </Row>

      <Divider />

      {/* 导出按钮 */}
      <div style={{ display: 'flex', justifyContent: 'center', gap: '12px' }}>
        <Button
          type="primary"
          size="large"
          icon={<DownloadOutlined />}
          loading={exportMutation.isPending}
          disabled={sections.length === 0}
          onClick={handleExport}
          style={{ borderRadius: '10px', minWidth: '160px' }}
        >
          {exportMutation.isPending ? '正在导出...' : `导出 ${format.toUpperCase()} 报告`}
        </Button>
        <Button
          size="large"
          icon={<ExportOutlined />}
          onClick={() => {
            setFormat('json')
            setSections(['users', 'consultations', 'knowledge', 'system'])
          }}
          style={{ borderRadius: '10px' }}
        >
          重置
        </Button>
      </div>

      {/* 导出摘要 */}
      <div style={{ marginTop: '24px', textAlign: 'center' }}>
        <Paragraph type="secondary" style={{ fontSize: '12px' }}>
          当前选择：{format.toUpperCase()} 格式 · {sections.length} 个模块
          {sections.length > 0
            ? ` · 包含 ${sections.map(s => sectionOptions.find(o => o.value === s)?.label).filter(Boolean).join('、')}`
            : ' · 尚未选择导出模块'}
        </Paragraph>
      </div>
    </div>
  )
}
