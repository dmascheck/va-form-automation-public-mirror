/**
 * MCAPS Storage Proxy
 * 
 * Minimal Express.js proxy for Azure Storage and Cosmos DB access
 * Enables local development in MCAPS-managed tenants
 * 
 * Authentication: Managed Identity (no connection strings)
 * Deployment: Azure App Service
 * Maintenance: Rarely changes (1-2 updates per project)
 */

const express = require('express');
const { DefaultAzureCredential } = require('@azure/identity');
const { TableClient, TableServiceClient } = require('@azure/data-tables');
const { BlobServiceClient } = require('@azure/storage-blob');
const { CosmosClient } = require('@azure/cosmos');

const app = express();
app.use(express.json({ limit: '50mb' }));
app.use(express.raw({ type: 'application/octet-stream', limit: '50mb' }));

// Initialize Azure clients with Managed Identity
const credential = new DefaultAzureCredential();
const storageAccount = process.env.STORAGE_ACCOUNT_NAME;
const cosmosEndpoint = process.env.COSMOS_ENDPOINT;

// Health check
app.get('/health', (req, res) => {
    res.json({
        status: 'healthy',
        timestamp: new Date().toISOString(),
        storageAccount: storageAccount || 'not configured',
        cosmosEndpoint: cosmosEndpoint || 'not configured',
    });
});

// ============================================================================
// TABLE STORAGE ENDPOINTS
// ============================================================================

// Get Entity
app.get('/api/table/:table/:partitionKey/:rowKey', async (req, res) => {
    try {
        const { table, partitionKey, rowKey } = req.params;
        const client = new TableClient(
            `https://${storageAccount}.table.core.windows.net`,
            table,
            credential
        );
        const entity = await client.getEntity(partitionKey, rowKey);
        res.json(entity);
    } catch (error) {
        console.error('Get entity error:', error);
        res.status(error.statusCode || 500).json({ error: error.message });
    }
});

// Create Entity
app.post('/api/table/:table', async (req, res) => {
    try {
        const { table } = req.params;
        const entity = req.body;
        const client = new TableClient(
            `https://${storageAccount}.table.core.windows.net`,
            table,
            credential
        );
        await client.createEntity(entity);
        res.json({ success: true });
    } catch (error) {
        console.error('Create entity error:', error);
        res.status(error.statusCode || 500).json({ error: error.message });
    }
});

// Update Entity
app.put('/api/table/:table', async (req, res) => {
    try {
        const { table } = req.params;
        const entity = req.body;
        const client = new TableClient(
            `https://${storageAccount}.table.core.windows.net`,
            table,
            credential
        );
        await client.updateEntity(entity, 'Merge');
        res.json({ success: true });
    } catch (error) {
        console.error('Update entity error:', error);
        res.status(error.statusCode || 500).json({ error: error.message });
    }
});

// Upsert Entity
app.put('/api/table/:table/upsert', async (req, res) => {
    try {
        const { table } = req.params;
        const entity = req.body;
        const client = new TableClient(
            `https://${storageAccount}.table.core.windows.net`,
            table,
            credential
        );
        await client.upsertEntity(entity, 'Merge');
        res.json({ success: true });
    } catch (error) {
        console.error('Upsert entity error:', error);
        res.status(error.statusCode || 500).json({ error: error.message });
    }
});

// Delete Entity
app.delete('/api/table/:table/:partitionKey/:rowKey', async (req, res) => {
    try {
        const { table, partitionKey, rowKey } = req.params;
        const client = new TableClient(
            `https://${storageAccount}.table.core.windows.net`,
            table,
            credential
        );
        await client.deleteEntity(partitionKey, rowKey);
        res.json({ success: true });
    } catch (error) {
        console.error('Delete entity error:', error);
        res.status(error.statusCode || 500).json({ error: error.message });
    }
});

// Query Entities
app.post('/api/table/:table/query', async (req, res) => {
    try {
        const { table } = req.params;
        const { filter, select, top } = req.body;
        const client = new TableClient(
            `https://${storageAccount}.table.core.windows.net`,
            table,
            credential
        );

        const queryOptions = {};
        if (filter) queryOptions.filter = filter;
        if (select) queryOptions.select = select;

        const entities = [];
        let count = 0;
        for await (const entity of client.listEntities({ queryOptions })) {
            entities.push(entity);
            count++;
            if (top && count >= top) break;
        }

        res.json(entities);
    } catch (error) {
        console.error('Query entities error:', error);
        res.status(error.statusCode || 500).json({ error: error.message });
    }
});

// List All Entities
app.get('/api/table/:table/list', async (req, res) => {
    try {
        const { table } = req.params;
        const client = new TableClient(
            `https://${storageAccount}.table.core.windows.net`,
            table,
            credential
        );

        const entities = [];
        for await (const entity of client.listEntities()) {
            entities.push(entity);
        }

        res.json(entities);
    } catch (error) {
        console.error('List entities error:', error);
        res.status(error.statusCode || 500).json({ error: error.message });
    }
});

// ============================================================================
// BLOB STORAGE ENDPOINTS
// ============================================================================

// Upload Blob
app.post('/api/blob/:container/:blob', async (req, res) => {
    try {
        const { container, blob } = req.params;
        const data = req.body.data || req.body;

        const blobServiceClient = new BlobServiceClient(
            `https://${storageAccount}.blob.core.windows.net`,
            credential
        );
        const containerClient = blobServiceClient.getContainerClient(container);

        // Create container if it doesn't exist
        await containerClient.createIfNotExists();

        const blockBlobClient = containerClient.getBlockBlobClient(blob);

        // Handle different data types
        let uploadData;
        if (typeof data === 'string') {
            uploadData = Buffer.from(data);
        } else if (Buffer.isBuffer(data)) {
            uploadData = data;
        } else {
            uploadData = Buffer.from(JSON.stringify(data));
        }

        await blockBlobClient.upload(uploadData, uploadData.length);
        res.json({ success: true, url: blockBlobClient.url });
    } catch (error) {
        console.error('Upload blob error:', error);
        res.status(error.statusCode || 500).json({ error: error.message });
    }
});

// Download Blob
app.get('/api/blob/:container/:blob', async (req, res) => {
    try {
        const { container, blob } = req.params;
        const blobServiceClient = new BlobServiceClient(
            `https://${storageAccount}.blob.core.windows.net`,
            credential
        );
        const containerClient = blobServiceClient.getContainerClient(container);
        const blobClient = containerClient.getBlobClient(blob);

        const downloadResponse = await blobClient.download();
        downloadResponse.readableStreamBody.pipe(res);
    } catch (error) {
        console.error('Download blob error:', error);
        res.status(error.statusCode || 500).json({ error: error.message });
    }
});

// Delete Blob
app.delete('/api/blob/:container/:blob', async (req, res) => {
    try {
        const { container, blob } = req.params;
        const blobServiceClient = new BlobServiceClient(
            `https://${storageAccount}.blob.core.windows.net`,
            credential
        );
        const containerClient = blobServiceClient.getContainerClient(container);
        const blobClient = containerClient.getBlobClient(blob);

        await blobClient.delete();
        res.json({ success: true });
    } catch (error) {
        console.error('Delete blob error:', error);
        res.status(error.statusCode || 500).json({ error: error.message });
    }
});

// List Blobs
app.get('/api/blob/:container/list', async (req, res) => {
    try {
        const { container } = req.params;
        const blobServiceClient = new BlobServiceClient(
            `https://${storageAccount}.blob.core.windows.net`,
            credential
        );
        const containerClient = blobServiceClient.getContainerClient(container);

        const blobs = [];
        for await (const blob of containerClient.listBlobsFlat()) {
            blobs.push(blob);
        }

        res.json(blobs);
    } catch (error) {
        console.error('List blobs error:', error);
        res.status(error.statusCode || 500).json({ error: error.message });
    }
});

// ============================================================================
// COSMOS DB ENDPOINTS
// ============================================================================

if (cosmosEndpoint) {
    const cosmosClient = new CosmosClient({
        endpoint: cosmosEndpoint,
        aadCredentials: credential,
    });

    // Get Document
    app.get('/api/cosmos/:database/:container/:id', async (req, res) => {
        try {
            const { database, container, id } = req.params;
            const { partitionKey } = req.query;

            const containerClient = cosmosClient.database(database).container(container);
            const { resource } = await containerClient.item(id, partitionKey).read();
            res.json(resource);
        } catch (error) {
            console.error('Get document error:', error);
            res.status(error.code || 500).json({ error: error.message });
        }
    });

    // Create Document
    app.post('/api/cosmos/:database/:container', async (req, res) => {
        try {
            const { database, container } = req.params;
            const document = req.body;

            const containerClient = cosmosClient.database(database).container(container);
            const { resource } = await containerClient.items.create(document);
            res.json(resource);
        } catch (error) {
            console.error('Create document error:', error);
            res.status(error.code || 500).json({ error: error.message });
        }
    });

    // Update Document
    app.put('/api/cosmos/:database/:container/:id', async (req, res) => {
        try {
            const { database, container, id } = req.params;
            const { partitionKey } = req.query;
            const document = req.body;

            const containerClient = cosmosClient.database(database).container(container);
            const { resource } = await containerClient.item(id, partitionKey).replace(document);
            res.json(resource);
        } catch (error) {
            console.error('Update document error:', error);
            res.status(error.code || 500).json({ error: error.message });
        }
    });

    // Upsert Document
    app.put('/api/cosmos/:database/:container/upsert', async (req, res) => {
        try {
            const { database, container } = req.params;
            const document = req.body;

            const containerClient = cosmosClient.database(database).container(container);
            const { resource } = await containerClient.items.upsert(document);
            res.json(resource);
        } catch (error) {
            console.error('Upsert document error:', error);
            res.status(error.code || 500).json({ error: error.message });
        }
    });

    // Delete Document
    app.delete('/api/cosmos/:database/:container/:id', async (req, res) => {
        try {
            const { database, container, id } = req.params;
            const { partitionKey } = req.query;

            const containerClient = cosmosClient.database(database).container(container);
            await containerClient.item(id, partitionKey).delete();
            res.json({ success: true });
        } catch (error) {
            console.error('Delete document error:', error);
            res.status(error.code || 500).json({ error: error.message });
        }
    });

    // Query Documents
    app.post('/api/cosmos/:database/:container/query', async (req, res) => {
        try {
            const { database, container } = req.params;
            const { query, parameters } = req.body;

            const containerClient = cosmosClient.database(database).container(container);
            const { resources } = await containerClient.items.query({
                query,
                parameters,
            }).fetchAll();

            res.json(resources);
        } catch (error) {
            console.error('Query documents error:', error);
            res.status(error.code || 500).json({ error: error.message });
        }
    });
}

// ============================================================================
// ERROR HANDLING
// ============================================================================

app.use((err, req, res, next) => {
    console.error('Unhandled error:', err);
    res.status(500).json({
        error: 'Internal server error',
        message: err.message,
    });
});

// ============================================================================
// START SERVER
// ============================================================================

const PORT = process.env.PORT || 8080;
app.listen(PORT, () => {
    console.log(`🚀 Storage proxy listening on port ${PORT}`);
    console.log(`📦 Storage Account: ${storageAccount || 'not configured'}`);
    console.log(`🌍 Cosmos Endpoint: ${cosmosEndpoint || 'not configured'}`);
    console.log(`✅ Health check: http://localhost:${PORT}/health`);
});
