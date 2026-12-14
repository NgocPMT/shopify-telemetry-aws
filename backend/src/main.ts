import { NestFactory } from '@nestjs/core';
import { AppModule } from './app.module.js';
import { configureApp } from './app.setup.js';
import { createAppLogger } from './logging.js';

async function bootstrap() {
  const app = await NestFactory.create(AppModule, {
    rawBody: true,
    logger: createAppLogger(),
  });
  await configureApp(app);
  await app.listen(process.env.PORT ?? 3000);
}
await bootstrap();
