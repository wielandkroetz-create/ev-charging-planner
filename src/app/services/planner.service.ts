import { Injectable, inject } from '@angular/core';

import {
  HttpClient,
  HttpParams
} from '@angular/common/http';

import {
  Observable,
  retry,
  timeout,
  timer
} from 'rxjs';


export interface HealthResponse {
  status: string;
  service: string;
}


export interface PriceSlot {
  slot: number;
  time: string;
  timestamp?: string;
  priceEurMwh?: number;
  priceCt: number;
}


export interface DataSourceInformation {
  provider: string;
  organization: string;
  originalDataSource: string;
  license: string;
  licenseUrl: string;
  apiEndpoint: string;
}


export interface DayAheadResponse {
  generatedAt?: string;
  deliveryDate?: string;
  availableFrom?: string;
  availableUntil?: string;
  timezone?: string;
  resolution?: string;
  intervalMinutes?: number;

  unitOriginal?: string;
  unitDisplay?: string;

  biddingZone: string;
  dataStatus: string;
  message?: string;

  source: DataSourceInformation;
  prices: PriceSlot[];
}


export interface OptimizationRequest {
  energyKwh: number;
  chargingPowerKw: number;
  providerMarkupCt: number;

  optimizationMethod:
    | 'lowest-cost'
    | 'balanced'
    | 'early-finish';

  departureTime: string;
  maxInterruptions: number;
}


export interface OptimizationMarketData {
  deliveryDate?: string;
  biddingZone?: string;
  dataStatus?: string;
  source?: DataSourceInformation;
}


export interface OptimizationResponse {
  optimizationMethod: string;

  energyKwh: number;
  deliveredEnergyKwh: number;
  missingEnergyKwh: number;
  chargingFeasible: boolean;

  chargingPowerKw: number;
  providerMarkupCt: number;

  departureTime: string;

  maxInterruptions: number;
  actualInterruptions: number;

  quartersNeeded: number;
  quartersSelected: number;

  estimatedCostEuro: number;

  startTime: string;
  endTime: string;

  selectedSlots: PriceSlot[];
  prices: PriceSlot[];

  marketData: OptimizationMarketData;
}


@Injectable({
  providedIn: 'root'
})
export class PlannerService {

  private readonly http = inject(
    HttpClient
  );

  private readonly apiUrl =
    'https://ev-charging-api.whitebay-f38f1bee.germanywestcentral.azurecontainerapps.io';

  private readonly requestTimeoutMs =
    45_000;


  /**
   * Prüft, ob FastAPI erreichbar ist.
   *
   * Bei minReplicas = 0 kann dieser Aufruf
   * den Azure-Container aufwecken.
   */
  checkHealth(): Observable<HealthResponse> {

    const url =
      `${this.apiUrl}/health`;

    console.log(
      '[PlannerService] Health-URL:',
      url
    );

    return this.http
      .get<HealthResponse>(url)
      .pipe(
        timeout(
          this.requestTimeoutMs
        ),

        retry({
          count: 4,

          delay: (
            error,
            retryCount
          ) => {

            console.warn(
              `[PlannerService] Health-Retry ${retryCount}`,
              error
            );

            const delayMilliseconds =
              Math.min(
                retryCount * 2_000,
                8_000
              );

            return timer(
              delayMilliseconds
            );

          }
        })
      );

  }


  /**
   * Lädt die DE-LU-Day-Ahead-Preise.
   *
   * Der Health-Check wird hier nicht erneut
   * ausgeführt, weil er bereits beim Start
   * der Anwendung erfolgt.
   */
  getPrices(
    refresh = false
  ): Observable<DayAheadResponse> {

    const params = new HttpParams()
      .set(
        'refresh',
        refresh.toString()
      );

    return this.http
      .get<DayAheadResponse>(
        `${this.apiUrl}/api/dayahead`,
        {
          params
        }
      )
      .pipe(
        timeout(
          this.requestTimeoutMs
        ),

        retry({
          count: 2,

          delay: (
            error,
            retryCount
          ) => {

            console.warn(
              `[PlannerService] Day-Ahead-Retry ${retryCount}`,
              error
            );

            return timer(
              retryCount * 2_000
            );

          }
        })
      );

  }


  /**
   * Startet die Ladeoptimierung.
   *
   * Auch hier erfolgt kein zusätzlicher
   * Health-Check.
   */
  optimize(
    payload: OptimizationRequest
  ): Observable<OptimizationResponse> {

    return this.http
      .post<OptimizationResponse>(
        `${this.apiUrl}/api/optimize`,
        payload
      )
      .pipe(
        timeout(
          this.requestTimeoutMs
        ),

        retry({
          count: 2,

          delay: (
            error,
            retryCount
          ) => {

            console.warn(
              `[PlannerService] Optimize-Retry ${retryCount}`,
              error
            );

            return timer(
              retryCount * 2_000
            );

          }
        })
      );

  }

}