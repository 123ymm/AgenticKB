package com.coremasterkb.serving.observability;

import com.coremasterkb.serving.domainpack.DomainSchemaEnsurer;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Component;

import javax.sql.DataSource;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.util.Collections;
import java.util.IdentityHashMap;
import java.util.Set;

/**
 * Read-only database schema contract validator for every routable DataSource.
 *
 * <p>All CREATE/ALTER/DROP work is owned by the container migration command before services
 * restart.  A missing or stale migration ledger is fatal: silently serving against a partial
 * schema would be more dangerous than refusing readiness.</p>
 */
@Component
public class ServingRuntimeSchemaInitializer implements DomainSchemaEnsurer {

    private static final Logger log = LoggerFactory.getLogger(ServingRuntimeSchemaInitializer.class);

    private static final String LEDGER_TABLE = "cmkb_schema_migrations";
    private static final String EXPECTED_SCHEMA_VERSION = "2026.09.user-lifecycle-retrieval-v1";
    // 1.1.14 勘误：迁移清单变更时必须同步本镜像（= manifest_checksum，与
    // mining contract.CURRENT_SCHEMA_CHECKSUM 同源）——漏刷会让 serving 启动
    // fail-closed 校验拒绝就绪。
    // 1.1.15 资产包替换：加 009（v2 向量 HNSW 索引）后刷新。
    // 2026-10-20 三次替换：009 修订（串行建索引，绕开 PG 容器 64MB /dev/shm）。
    // 2026-10-26 整库导出：加 010（kb_export_tasks）后刷新。
    // 63号批次1：加 010（wiki 制品底座四表+页面单元 HNSW）后刷新。
    // 66号批次1：加 011（wiki 目录草稿表 kb_wiki_tocs）后刷新。
    // 2026-11-10 合并 fzl194/master：整库导出与 wiki 两条分支各自用掉 010——
    // 迁移 id 含日期+表名全局唯一（双 010 保留，ledger 按整串 id 记账），合并后刷新。
    // 67号工作台 MVP：加 012（kb_workspace_* 七表）后刷新。
    // 图片VLM图注方案B：加 013（asset_figure_caption_cache）后刷新。
    // S1 文件格式支持补全：加 014（快照 MIME 白名单放宽，legacy office）后刷新。
    // S2 文件格式支持补全：加 015（快照 MIME 白名单放宽，csv/json）后刷新。
    // S3 文件格式支持补全：加 016（快照 MIME 白名单放宽，image png/jpeg）后刷新。
    // PR#16 Wiki 升级合并：加 017/018（kb_wiki_draft_schemas + kb_wiki_compile_pages，
    // 原分支 013/014 重编号）后刷新。
    private static final String EXPECTED_SCHEMA_CHECKSUM =
            "0e2a4d03beeb81e7bae1bcee39a77f2d7c6492b6c798c9c1c3c502bc94065e82";
    private static final String EXPECTED_SCHEMA_MARKER =
            "schema/" + EXPECTED_SCHEMA_VERSION;

    private final DataSource defaultDataSource;

    /**
     * DataSources already validated, by identity — all domains currently share the default
     * DataSource, so checking it once is sufficient.
     */
    private final Set<DataSource> ensured =
            Collections.newSetFromMap(Collections.synchronizedMap(new IdentityHashMap<>()));

    public ServingRuntimeSchemaInitializer(@Qualifier("defaultDataSource") DataSource defaultDataSource) {
        this.defaultDataSource = defaultDataSource;
    }

    @EventListener(ApplicationReadyEvent.class)
    public void initDefaultSchema() {
        ensure(defaultDataSource, "__default__");
    }

    @Override
    public void ensure(DataSource dataSource, String domain) {
        if (dataSource == null || ensured.contains(dataSource)) {
            return;
        }
        validate(dataSource, domain);
        ensured.add(dataSource);
    }

    private void validate(DataSource dataSource, String domain) {
        try (Connection conn = dataSource.getConnection()) {
            if (!ledgerExists(conn)) {
                throw new IllegalStateException("database migration required: ledger missing");
            }
            if (!expectedVersionExists(conn)) {
                throw new IllegalStateException(
                        "database migration required: expected schema " + EXPECTED_SCHEMA_VERSION);
            }
            log.info("Serving database schema validated for domain '{}': {}",
                    domain, EXPECTED_SCHEMA_VERSION);
        } catch (Exception e) {
            throw new IllegalStateException(
                    "Database schema contract failed for domain '" + domain + "': "
                            + e.getMessage(), e);
        }
    }

    private boolean ledgerExists(Connection conn) throws Exception {
        try (PreparedStatement statement = conn.prepareStatement(
                "SELECT to_regclass(?) IS NOT NULL")) {
            statement.setString(1, "public." + LEDGER_TABLE);
            try (ResultSet result = statement.executeQuery()) {
                return result.next() && result.getBoolean(1);
            }
        }
    }

    private boolean expectedVersionExists(Connection conn) throws Exception {
        try (PreparedStatement statement = conn.prepareStatement(
                "SELECT EXISTS (SELECT 1 FROM " + LEDGER_TABLE
                        + " WHERE migration_id = ? AND checksum = ?"
                        + " AND details_json->>'schema_version' = ?)")) {
            statement.setString(1, EXPECTED_SCHEMA_MARKER);
            statement.setString(2, EXPECTED_SCHEMA_CHECKSUM);
            statement.setString(3, EXPECTED_SCHEMA_VERSION);
            try (ResultSet result = statement.executeQuery()) {
                return result.next() && result.getBoolean(1);
            }
        }
    }
}
